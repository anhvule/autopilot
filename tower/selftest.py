"""Rule filter, dedupe and the chat-id guard on fakes. Run via `python3 selftest.py` at the plugin root."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tower as tw  # noqa: E402


class Sender:
    def __init__(self): self.sent = []
    def send(self, chat, text, buttons=None): self.sent.append((chat, text))


class Tower(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["HARNESS_HOME"] = tmp.name
        self.addCleanup(os.environ.pop, "HARNESS_HOME")
        self.ledger = Path(tmp.name) / "autopilot" / "ledger.json"
        self.ledger.parent.mkdir(parents=True)
        self.s, self.cfg = Sender(), {"chat_id": 42}

    def set_ledger(self, **tickets):
        self.ledger.write_text(json.dumps({"tickets": tickets}))

    def passed(self, shadow=False):
        return tw.run_pass(self.cfg, self.s, shadow)

    def test_blocked_and_delivered_are_sent_to_the_owner_chat_only(self):
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "A-1 needs you: pick a colour"},
                           "A-2": {"status": "running", "repo": "ios"},
                           "A-3": {"status": "delivered", "repo": "ios", "detail": "A-3 delivered https://x/3"}})
        self.passed()
        self.assertEqual(sorted(t for _, t in self.s.sent),
                         ["PR ready · A-3 delivered https://x/3", "needs you · A-1 needs you: pick a colour"])
        self.assertEqual({c for c, _ in self.s.sent}, {42})

    def test_dedupe_survives_a_restart_and_a_new_episode_is_sent_again(self):
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "one"}})
        self.passed()
        self.passed()
        self.assertEqual(len(self.s.sent), 1)  # the second pass re-reads seen.log from disk
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "two"}})
        self.passed()
        self.assertEqual(len(self.s.sent), 2)

    def test_rules_filter_before_sending_and_removal_is_a_new_line(self):
        path = tw.tower_dir() / "rules.toml"
        rid = tw.append_rule(path, "add", "mute_repo", "ios")
        tw.append_rule(path, "add", "mute_keyword", "colour")
        self.set_ledger(**{"A-1": {"status": "delivered", "repo": "ios", "detail": "x"},
                           "A-2": {"status": "delivered", "repo": "api", "detail": "pick a colour"},
                           "A-3": {"status": "delivered", "repo": "api", "detail": "other"}})
        self.passed()
        self.assertEqual([t for _, t in self.s.sent], ["PR ready · other"])
        before = path.read_text()
        tw.append_rule(path, "cancel", cancels=rid)
        self.assertTrue(path.read_text().startswith(before))  # appended, never edited in place
        self.assertEqual([r["kind"] for r in tw.read_rules(path)], ["mute_keyword"])

    def test_a_stale_event_is_dropped_by_the_real_state_check(self):
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "x"}})
        events = tw.ledger_events(self.ledger)
        self.set_ledger(**{"A-1": {"status": "running", "repo": "ios"}})
        self.assertFalse(tw.still_true(events[0], self.ledger))

    def test_shadow_mode_logs_and_sends_nothing(self):
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "x"}})
        self.assertEqual(len(self.passed(shadow=True)), 1)
        self.assertEqual(self.s.sent, [])
        self.assertIn("would send", (tw.tower_dir() / "shadow.log").read_text())

    def test_chat_id_guard_drops_other_chats(self):
        mine = {"message": {"chat": {"id": 42}, "text": "hi"}}
        theirs = {"message": {"chat": {"id": 7}, "text": "hi"}}
        tap = {"callback_query": {"message": {"chat": {"id": 7}}}}
        self.assertTrue(tw.from_owner(mine, 42))
        self.assertFalse(tw.from_owner(theirs, 42))
        self.assertFalse(tw.from_owner(tap, 42))
        self.assertFalse(tw.from_owner({}, 42))

    def test_the_ledger_is_never_written(self):
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "x"}})
        before = self.ledger.read_bytes()
        self.passed()
        self.assertEqual(self.ledger.read_bytes(), before)

    def hub_fixture(self):
        hub = Path(os.environ["HARNESS_HOME"]) / "hub"
        f = hub / "tasks" / "checkout" / "clarify" / "A-1.md"
        f.parent.mkdir(parents=True)
        f.write_text("\n## Q1\nstatus: NEEDS-OWNER\nblocking: true\ncontext: Round up or down?\n"
                     "options: up | down\nanswer:\nsource:\n")
        self.cfg.update(hub_root=str(hub), clarify_globs=[str(hub / "tasks" / "*" / "clarify" / "*.md")])
        return f

    def tap(self, data, chat=42):
        return {"update_id": 1, "callback_query": {"data": data, "message": {"chat": {"id": chat}}}}

    def test_a_needs_owner_question_is_sent_with_one_button_per_option(self):
        self.hub_fixture()
        self.set_ledger()
        events = tw.clarify_events(self.cfg["clarify_globs"])
        self.assertEqual([b[0] for b in events[0]["buttons"]], ["up", "down"])
        self.assertEqual(events[0]["buttons"][1][1], "ans|checkout|A-1|Q1|1")
        self.passed()
        self.assertEqual(self.s.sent[0][1], "question · A-1 Q1: Round up or down?")

    def test_a_tap_answers_through_hub_with_an_owner_source(self):
        self.hub_fixture()
        calls = []

        class Done:
            returncode, stdout = 0, ""

        def fake_run(cmd, **kw):
            calls.append((cmd, kw["cwd"]))
            return Done()

        reply = tw.handle_update(self.tap("ans|checkout|A-1|Q1|1"), self.cfg, fake_run)
        self.assertEqual(reply, "A-1 Q1: answered 'down'")
        cmd = calls[0][0]
        self.assertEqual(cmd[2:7], ["clarify", "answer", "checkout", "A-1", "Q1"])
        self.assertEqual(cmd[cmd.index("--answer") + 1], "down")
        self.assertEqual(cmd[cmd.index("--source") + 1], "owner via Tower")

    def test_taps_from_other_chats_or_with_unsafe_data_run_nothing(self):
        self.hub_fixture()
        boom = lambda *a, **k: self.fail("must not run")  # noqa: E731
        self.assertIsNone(tw.handle_update(self.tap("ans|checkout|A-1|Q1|0", chat=7), self.cfg, boom))
        self.assertIsNone(tw.handle_update(self.tap("ans|../x|A-1|Q1|0"), self.cfg, boom))
        self.assertIsNone(tw.handle_update(self.tap("ans|checkout|A-1|Q1|0|extra"), self.cfg, boom))
        self.assertIn("no longer open", tw.handle_update(self.tap("ans|checkout|A-1|Q1|9"), self.cfg, boom))

    def test_an_answered_question_is_dropped_before_sending(self):
        f = self.hub_fixture()
        ev = tw.clarify_events(self.cfg["clarify_globs"])[0]
        f.write_text(f.read_text().replace("NEEDS-OWNER", "ANSWERED"))
        self.assertFalse(tw.still_true(ev, self.ledger))

    def test_rules_never_mute_a_needs_you_event(self):
        tw.append_rule(tw.tower_dir() / "rules.toml", "add", "mute_repo", "ios")
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "x"},
                           "A-2": {"status": "delivered", "repo": "ios", "detail": "y"}})
        self.passed()
        self.assertEqual([t for _, t in self.s.sent], ["needs you · x"])

    def test_quiet_notices_offer_a_mute_button_and_needs_you_never_does(self):
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "x"},
                           "A-2": {"status": "delivered", "repo": "ios", "detail": "y"}})
        by = {e["ticket"]: e["buttons"] for e in tw.ledger_events(self.ledger)}
        self.assertEqual(by["A-1"], [])
        self.assertEqual(by["A-2"], [("Mute ios", "rule|add|mute_repo|ios")])

    def test_tapping_add_appends_a_rule_and_undo_cancels_it(self):
        path = tw.tower_dir() / "rules.toml"
        reply = tw.handle_update(self.tap("rule|add|mute_repo|ios"), self.cfg)
        self.assertIn("rule added", reply)
        rid = tw.read_rules(path)[0]["id"]
        self.assertIn("already muted", tw.handle_update(self.tap("rule|add|mute_repo|ios"), self.cfg))
        self.assertIn("removed", tw.handle_update(self.tap(f"rule|cancel|{rid}"), self.cfg))
        self.assertEqual(tw.read_rules(path), [])
        self.assertIn("already gone", tw.handle_update(self.tap(f"rule|cancel|{rid}"), self.cfg))

    def test_rule_taps_from_other_chats_or_bad_kinds_change_nothing(self):
        path = tw.tower_dir() / "rules.toml"
        self.assertIsNone(tw.handle_update(self.tap("rule|add|mute_repo|ios", chat=7), self.cfg))
        self.assertIsNone(tw.handle_update(self.tap("rule|add|mute_everything|ios"), self.cfg))
        self.assertIsNone(tw.handle_update(self.tap("rule|add|mute_repo|a b"), self.cfg))
        self.assertEqual(tw.read_rules(path), [])

    def test_invalid_rule_kind_is_refused(self):
        with self.assertRaises(ValueError):
            tw.append_rule(tw.tower_dir() / "rules.toml", "add", "mute_everything", "x")

    def test_haiku_sorts_slack_into_my_work_or_silent(self):
        def sorter(msg):
            return "my_work" if "please look" in msg["text"] else "silent"

        self.assertEqual(tw.sort_slack({"text": "please look at this"}, sorter), "my_work")
        self.assertEqual(tw.sort_slack({"text": "lunch plans?"}, sorter), "silent")

    def test_silent_slack_is_checked_once_and_kept_nowhere(self):
        class FakeSlack:
            def pull(self, channels, oldest=None, mention=None):
                return [
                    {"channel": "eng", "ts": "1.0", "text": "lunch plans?", "mention": False},
                    {"channel": "eng", "ts": "2.0", "text": "please look at the flaky test", "mention": False},
                ]

        def sorter(msg):
            return "my_work" if "please look" in msg["text"] else "silent"

        self.cfg.update(slack_channels=["eng"], slack_interval=0)
        seen = tw.Seen(tw.tower_dir() / "seen.log")
        events = tw.slack_events(self.cfg, FakeSlack(), sorter, seen)
        self.assertEqual([e["key"] for e in events], ["slack:eng:2.0"])
        self.assertIn("slack:eng:1.0", seen.keys)
        self.assertNotIn("slack:eng:2.0", seen.keys)  # my_work waits for the send path
        tower = tw.tower_dir()
        self.assertFalse((tower / "slack_inbox").exists())
        self.assertFalse(any(p.name.startswith("slack") and p.suffix in {".json", ".toml", ".md"}
                             for p in tower.iterdir() if p.is_file()))
        # second pull: silent stays checked; my_work still offered until seen after send
        events2 = tw.slack_events(self.cfg, FakeSlack(), sorter, seen)
        self.assertEqual([e["key"] for e in events2], ["slack:eng:2.0"])

    def test_only_mentions_and_configured_channels_are_watched(self):
        class FakeSlack:
            def pull(self, channels, oldest=None, mention=None):
                return [
                    {"channel": "eng", "ts": "1.0", "text": "please look eng", "mention": False},
                    {"channel": "random", "ts": "2.0", "text": "please look random", "mention": False},
                    {"channel": "ops", "ts": "3.0", "text": "please look ops mention", "mention": True},
                ]

        sorter = lambda msg: "my_work"
        self.cfg.update(slack_channels=["eng"])
        seen = tw.Seen(tw.tower_dir() / "seen.log")
        events = tw.slack_events(self.cfg, FakeSlack(), sorter, seen)
        self.assertEqual(sorted(e["key"] for e in events), ["slack:eng:1.0", "slack:ops:3.0"])

    def test_my_work_slack_survives_to_send_and_mute_channel_filters(self):
        class FakeSlack:
            def pull(self, channels, oldest=None, mention=None):
                return [
                    {"channel": "eng", "ts": "1.0", "text": "noise", "mention": False},
                    {"channel": "eng", "ts": "2.0", "text": "please look", "mention": False},
                    {"channel": "ops", "ts": "3.0", "text": "please look ops", "mention": True},
                ]

        sorter = lambda msg: "my_work" if "please look" in msg["text"] else "silent"
        self.set_ledger()
        self.cfg.update(slack_channels=["eng", "ops"], slack_interval=0)
        tw.run_pass(self.cfg, self.s, shadow=False, slack=FakeSlack(), sorter=sorter)
        self.assertEqual(sorted(t for _, t in self.s.sent),
                         ["slack · #eng: please look", "slack · #ops: please look ops"])
        seen = (tw.tower_dir() / "seen.log").read_text()
        self.assertIn("slack:eng:1.0", seen)  # silent checked
        self.assertIn("slack:eng:2.0", seen)  # sent → seen
        # mute ops; a fresh eng my_work still sends, muted channel does not
        tw.append_rule(tw.tower_dir() / "rules.toml", "add", "mute_channel", "ops")
        self.s.sent.clear()
        class FakeSlack2:
            def pull(self, channels, oldest=None, mention=None):
                return [
                    {"channel": "eng", "ts": "4.0", "text": "please look again", "mention": False},
                    {"channel": "ops", "ts": "5.0", "text": "please look muted", "mention": True},
                ]
        tw.run_pass(self.cfg, self.s, shadow=False, slack=FakeSlack2(), sorter=sorter)
        self.assertEqual([t for _, t in self.s.sent], ["slack · #eng: please look again"])
        # shadowed path logs instead of sending
        self.s.sent.clear()
        class FakeSlack3:
            def pull(self, channels, oldest=None, mention=None):
                return [{"channel": "eng", "ts": "6.0", "text": "please look shadow", "mention": False}]
        out = tw.run_pass(self.cfg, self.s, shadow=True, slack=FakeSlack3(), sorter=sorter)
        self.assertEqual(out, ["slack · #eng: please look shadow"])
        self.assertEqual(self.s.sent, [])
        self.assertIn("please look shadow", (tw.tower_dir() / "shadow.log").read_text())

    def test_haiku_sorter_reads_cli_token(self):
        calls = []

        class Done:
            returncode, stdout = 0, "my_work\n"

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return Done()

        sorter = tw.make_haiku_sorter({"ai": {"haiku": {"cmd": "claude", "model": "haiku"}}}, fake_run)
        self.assertEqual(sorter({"text": "please look"}), "my_work")
        self.assertEqual(calls[0][:4], ["claude", "--model", "haiku", "-p"])

        class Silent:
            returncode, stdout = 0, "silent"

        self.assertEqual(tw.make_haiku_sorter({}, lambda *a, **k: Silent())({"text": "hi"}), "silent")

    def test_slack_pull_waits_for_its_own_cadence(self):
        pulls = []

        class FakeSlack:
            def pull(self, channels, oldest=None, mention=None):
                pulls.append(list(channels))
                return [{"channel": "eng", "ts": f"{len(pulls)}.0",
                         "text": "please look", "mention": False}]

        sorter = lambda msg: "my_work"
        self.set_ledger()
        self.cfg.update(slack_channels=["eng"], slack_interval=900)
        tw.run_pass(self.cfg, self.s, shadow=False, slack=FakeSlack(), sorter=sorter, now=1_000.0)
        tw.run_pass(self.cfg, self.s, shadow=False, slack=FakeSlack(), sorter=sorter, now=1_100.0)
        self.assertEqual(len(pulls), 1)  # still inside the 15-minute window
        tw.run_pass(self.cfg, self.s, shadow=False, slack=FakeSlack(), sorter=sorter, now=1_000.0 + 900)
        self.assertEqual(len(pulls), 2)

    def test_haiku_reply_my_work_with_a_space_counts_as_my_work(self):
        class Done:
            returncode, stdout = 0, "my work\n"

        sorter = tw.make_haiku_sorter({}, lambda *a, **k: Done())
        self.assertEqual(sorter({"text": "please look"}), "my_work")

    def test_mention_and_history_collapse_to_one_channel_id(self):
        # Configured id + mention payload keyed by name used to double-notify.
        self.cfg.update(slack_channels=["C0123ENG1"], slack_mention="U012OWNER")
        events = tw.slack_events(self.cfg, ApiSlack(_eng_api), lambda m: "my_work",
                                 tw.Seen(tw.tower_dir() / "seen.log"))
        self.assertEqual([e["key"] for e in events], ["slack:C0123ENG1:100.1"])
        self.assertEqual(events[0]["channel"], "eng")
        self.assertIn("#eng:", events[0]["text"])

    def test_a_channel_name_is_resolved_and_the_query_targets_the_mention(self):
        calls = []

        def handler(method, fields):
            calls.append((method, dict(fields)))
            return _eng_api(method, fields)

        (tw.tower_dir()).mkdir(parents=True, exist_ok=True)
        (tw.tower_dir() / "slack_pulled_at").write_text("1700000000\n")
        self.cfg.update(slack_channels=["#eng"], slack_mention="U012OWNER")
        tw.slack_events(self.cfg, ApiSlack(handler), lambda m: "silent",
                        tw.Seen(tw.tower_dir() / "seen.log"))
        search = [f for m, f in calls if m == "search.messages"]
        history = [f for m, f in calls if m == "conversations.history"]
        self.assertTrue(search)
        self.assertIn("<@U012OWNER>", search[0].get("query", ""))
        self.assertNotIn("is:mention", search[0].get("query", ""))
        # 1700000000 is 2023-11-14 22:13:20 UTC. Slack after: excludes that date,
        # so the query must start two UTC days earlier (timezone margin).
        self.assertIn("after:2023-11-12", search[0].get("query", ""))
        self.assertNotIn("after:2023-11-14", search[0].get("query", ""))
        self.assertEqual(history[0].get("channel"), "C0123ENG1")
        self.assertEqual(str(history[0].get("oldest")), "1700000000")
        self.assertLessEqual(int(history[0].get("limit", "999")), 100)

    def test_mention_search_after_is_two_utc_days_before_the_cursor(self):
        # Slack after:YYYY-MM-DD excludes that calendar day. The cursor day
        # itself must still match, plus one extra day for the token timezone.
        q = tw.mention_query("U012OWNER", "1700000000")
        self.assertIn("<@U012OWNER>", q)
        self.assertIn("after:2023-11-12", q)
        self.assertNotIn("after:2023-11-13", q)
        self.assertNotIn("after:2023-11-14", q)
        self.assertNotIn("after:", tw.mention_query("U012OWNER", None))

    def test_a_failed_channel_list_is_not_cached_and_does_not_advance_the_stamp(self):
        lists = []

        def handler(method, fields):
            if method == "conversations.list":
                lists.append(fields.get("cursor") or "")
                return {"ok": False, "error": "ratelimited"}
            if method == "search.messages":
                return {"ok": True, "messages": {"matches": []}}
            if method == "conversations.history":
                return {"ok": True, "messages": [{"ts": "80.1", "text": "should wait"}]}
            return {"ok": False, "error": "unexpected"}

        slack = ApiSlack(handler)
        self.set_ledger()
        self.cfg.update(slack_channels=["#eng"], slack_mention="U012OWNER", slack_interval=900)
        with self.assertRaises(RuntimeError):
            tw.run_pass(self.cfg, self.s, shadow=False, slack=slack,
                        sorter=lambda m: "my_work", now=2_000.0)
        self.assertFalse((tw.tower_dir() / "slack_pulled_at").exists())
        self.assertEqual(self.s.sent, [])
        self.assertIsNone(getattr(slack, "_names", None))
        with self.assertRaises(RuntimeError):
            slack.resolve_channel("#eng")
        self.assertGreaterEqual(len(lists), 2)  # empty failure was not kept
        self.assertIsNone(getattr(slack, "_names", None))

    def test_a_failed_later_list_page_is_not_cached(self):
        lists = []

        def handler(method, fields):
            if method == "conversations.list":
                lists.append(fields.get("cursor") or "")
                if fields.get("cursor") != "page-2":
                    return {"ok": True, "channels": [{"id": "C0123ENG1", "name": "eng"}],
                            "response_metadata": {"next_cursor": "page-2"}}
                return {"ok": False, "error": "ratelimited"}
            return {"ok": False, "error": "unexpected"}

        slack = ApiSlack(handler)
        with self.assertRaises(RuntimeError):
            slack.resolve_channel("#eng")
        self.assertIsNone(getattr(slack, "_names", None))
        with self.assertRaises(RuntimeError):
            slack.resolve_channel("#eng")
        self.assertGreaterEqual(len(lists), 3)  # page 1 was not kept
        self.assertIsNone(getattr(slack, "_names", None))

    def test_an_unknown_name_after_a_complete_list_resolves_to_no_id(self):
        calls = []

        def handler(method, fields):
            calls.append(method)
            if method == "conversations.list":
                return {"ok": True, "channels": [{"id": "C0123ENG1", "name": "eng"}],
                        "response_metadata": {"next_cursor": ""}}
            return {"ok": False, "error": "unexpected"}

        slack = ApiSlack(handler)
        self.assertEqual(slack.resolve_channel("#nope"), (None, "nope"))
        self.assertEqual(slack._history("#nope"), [])
        self.assertEqual(slack.resolve_channel("eng"), ("C0123ENG1", "eng"))
        self.assertEqual(calls.count("conversations.list"), 1)

    def test_an_id_configured_channel_shows_the_listed_name(self):
        def handler(method, fields):
            if method == "conversations.list":
                return {"ok": True, "channels": [{"id": "C0123ENG1", "name": "eng"}],
                        "response_metadata": {"next_cursor": ""}}
            if method == "conversations.history":
                return {"ok": True, "messages": [{"ts": "70.1", "text": "from history"}]}
            return {"ok": False, "error": "unexpected"}

        self.cfg.update(slack_channels=["C0123ENG1"])
        events = tw.slack_events(self.cfg, ApiSlack(handler), lambda m: "my_work",
                                 tw.Seen(tw.tower_dir() / "seen.log"))
        self.assertEqual(events[0]["channel"], "eng")
        self.assertEqual(events[0]["channel_id"], "C0123ENG1")
        self.assertIn("slack · #eng:", events[0]["text"])

    def test_mute_by_channel_name_matches_an_id_configured_channel(self):
        def handler(method, fields):
            if method == "conversations.list":
                return {"ok": True, "channels": [{"id": "C0123ENG1", "name": "eng"}],
                        "response_metadata": {"next_cursor": ""}}
            if method == "conversations.history":
                return {"ok": True, "messages": [{"ts": "70.2", "text": "from history"}]}
            return {"ok": False, "error": "unexpected"}

        self.set_ledger()
        self.cfg.update(slack_channels=["C0123ENG1"], slack_interval=0)
        tw.append_rule(tw.tower_dir() / "rules.toml", "add", "mute_channel", "eng")
        tw.run_pass(self.cfg, self.s, shadow=False, slack=ApiSlack(handler),
                    sorter=lambda m: "my_work")
        self.assertEqual(self.s.sent, [])

    def test_id_configured_channel_does_not_commit_when_the_name_list_fails(self):
        """Directory failure must abort like any other pull error: no send, no seen, no stamp."""
        def handler(method, fields):
            if method == "conversations.list":
                return {"ok": False, "error": "ratelimited"}
            if method == "conversations.history":
                return {"ok": True, "messages": [{"ts": "70.3", "text": "from history"}]}
            return {"ok": False, "error": "unexpected"}

        self.set_ledger()
        self.cfg.update(slack_channels=["C0123ENG1"], slack_interval=900)
        tw.tower_dir().mkdir(parents=True, exist_ok=True)
        (tw.tower_dir() / "slack_pulled_at").write_text("1000\n")
        slack = ApiSlack(handler)
        with self.assertRaises(RuntimeError):
            tw.run_pass(self.cfg, self.s, shadow=False, slack=slack,
                        sorter=lambda m: "my_work", now=2_000.0)
        self.assertEqual((tw.tower_dir() / "slack_pulled_at").read_text().strip(), "1000")
        self.assertEqual(self.s.sent, [])
        seen = tw.tower_dir() / "seen.log"
        self.assertFalse(seen.exists())
        self.assertIsNone(getattr(slack, "_names", None))

    def test_one_bad_channel_does_not_drop_mentions_or_a_good_channel(self):
        def handler(method, fields):
            if method == "search.messages":
                return {"ok": True, "messages": {"matches": [{
                    "ts": "50.1", "text": "ping",
                    "channel": {"id": "C0123OPS1", "name": "ops"},
                }]}}
            if method == "conversations.list":
                return {"ok": True, "channels": [{"id": "C0123ENG1", "name": "eng"}]}
            if method == "conversations.history":
                if fields.get("channel") in {"C0000GONE", "gone", "missing"}:
                    return {"ok": False, "error": "channel_not_found"}
                if fields.get("channel") != "C0123ENG1":
                    return {"ok": False, "error": "channel_not_found"}
                return {"ok": True, "messages": [{"ts": "60.2", "text": "in eng"}]}
            return {"ok": False, "error": "unexpected"}

        self.cfg.update(slack_channels=["C0000GONE", "#eng"], slack_mention="U012OWNER")
        events = tw.slack_events(self.cfg, ApiSlack(handler), lambda m: "my_work",
                                 tw.Seen(tw.tower_dir() / "seen.log"))
        self.assertEqual(sorted(e["key"] for e in events),
                         ["slack:C0123ENG1:60.2", "slack:C0123OPS1:50.1"])

    def test_mute_channel_matches_a_channel_id_on_a_normalized_event(self):
        self.set_ledger()
        self.cfg.update(slack_channels=["C0123ENG1"], slack_mention="U012OWNER", slack_interval=0)
        tw.append_rule(tw.tower_dir() / "rules.toml", "add", "mute_channel", "C0123ENG1")
        tw.run_pass(self.cfg, self.s, shadow=False, slack=ApiSlack(_eng_api), sorter=lambda m: "my_work")
        self.assertEqual(self.s.sent, [])

    def test_main_opens_slack_for_a_mention_target_without_channels_or_env_token(self):
        self._write_tower_config('chat_id = 42\nshadow = true\nslack_mention = "U012OWNER"\n')
        opened = []

        class Factory:
            def __init__(self, *a, **k):
                opened.append("init")

            def pull(self, channels, oldest=None, mention=None):
                opened.append((list(channels), mention))
                return []

        self._without_slack_env()
        tw.main(["run", "--once", "--shadow"], sender=Sender(), slack_factory=Factory,
                sorter=lambda m: "silent", token_lookup=lambda: "")
        self.assertEqual(opened[0], "init")
        self.assertEqual(opened[1], ([], "U012OWNER"))

    def test_main_opens_slack_when_the_keychain_has_a_token(self):
        self._write_tower_config("chat_id = 42\nshadow = true\n")
        opened = []

        class Factory:
            def __init__(self, *a, **k):
                opened.append("init")

            def pull(self, channels, oldest=None, mention=None):
                return []

        self._without_slack_env()
        tw.main(["run", "--once", "--shadow"], sender=Sender(), slack_factory=Factory,
                sorter=lambda m: "silent", token_lookup=lambda: "xoxp-keychain")
        self.assertEqual(opened, ["init"])

    def test_main_skips_slack_when_nothing_is_configured(self):
        self._write_tower_config("chat_id = 42\nshadow = true\n")
        opened = []

        class Factory:
            def __init__(self, *a, **k):
                opened.append("init")

            def pull(self, channels, oldest=None, mention=None):
                return []

        self._without_slack_env()
        tw.main(["run", "--once", "--shadow"], sender=Sender(), slack_factory=Factory,
                sorter=lambda m: "silent", token_lookup=lambda: "")
        self.assertEqual(opened, [])

    def _write_tower_config(self, body: str) -> None:
        d = tw.tower_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.toml").write_text(body)

    def _without_slack_env(self) -> None:
        saved = os.environ.pop("TOWER_SLACK_TOKEN", None)

        def restore():
            if saved is None:
                os.environ.pop("TOWER_SLACK_TOKEN", None)
            else:
                os.environ["TOWER_SLACK_TOKEN"] = saved

        self.addCleanup(restore)


class ApiSlack(tw.Slack):
    """Real Slack.pull / history / mention query, canned Web API replies. No Keychain."""

    def __init__(self, handler):
        self.token = "xoxp-test"
        self.handler = handler

    def call(self, method, **fields):
        body = self.handler(method, fields)
        if not body.get("ok"):
            raise RuntimeError(f"slack {method}: {body.get('error', 'unknown')}")
        return body


def _eng_api(method, fields):
    if method == "search.messages":
        return {"ok": True, "messages": {"matches": [{
            "ts": "100.1", "text": "please look",
            "channel": {"id": "C0123ENG1", "name": "eng"},
        }]}}
    if method == "conversations.list":
        return {"ok": True, "channels": [{"id": "C0123ENG1", "name": "eng"}],
                "response_metadata": {"next_cursor": ""}}
    if method == "conversations.history":
        return {"ok": True, "messages": [{"ts": "100.1", "text": "please look"}]}
    return {"ok": False, "error": "unexpected"}


if __name__ == "__main__":
    unittest.main()
