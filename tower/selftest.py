"""Rule filter, dedupe and the chat-id guard on fakes. Run via `python3 selftest.py` at the plugin root."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tower as tw  # noqa: E402
import verification  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "autopilot"))
import autopilot  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from support import HARNESS, Repo, asks_again, racing  # noqa: E402

GUARD = Path(__file__).resolve().parents[1] / "hooks" / "guard.py"


class Sender:
    def __init__(self): self.sent = []
    def send(self, chat, text, buttons=None): self.sent.append((chat, text, buttons or []))
    def updates(self, offset): return []  # live poll path; tests never hit the network


class MemSlack:
    """In-memory Slack: pull + still_true re-fetch + optional post."""

    def __init__(self, msgs=None):
        self.msgs = list(msgs or [])
        self.posts = []

    def pull(self, channels, oldest=None, mention=None):
        return list(self.msgs)

    def message(self, channel, ts):
        for m in self.msgs:
            if m["channel"] == channel and str(m["ts"]) == str(ts):
                return dict(m)
        return None

    def post(self, channel, text, thread_ts=None):
        tw.require_slack_send_armed()
        self.posts.append({"channel": channel, "text": text, "thread_ts": thread_ts})
        return {"ok": True}


class MemLinear:
    """In-memory Linear: pull + still_true re-fetch."""

    def __init__(self, issues=None):
        self.issues = list(issues or [])

    def pull(self):
        return [{"id": i["id"], "title": i.get("title", "")} for i in self.issues]

    def issue(self, tid):
        for i in self.issues:
            if i["id"] == tid:
                return dict(i)
        return None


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

    def write_autopilot_repo(self, name, path):
        cfg = Path(os.environ["HARNESS_HOME"]) / "autopilot" / "config.toml"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        existing = cfg.read_text() if cfg.exists() else ""
        cfg.write_text(existing + f'\n[repos.{name}]\npath = "{path}"\n')

    def write_handoff(self, repo_path, tid, needs_you):
        path = Path(repo_path) / "task" / tid / "handoff.md"
        path.parent.mkdir(parents=True)
        path.write_text(f"# {tid} handoff\n\n## Needs you\n{needs_you}\n\n## Decided for you\n- shipped as drafted.\n")
        return path

    def test_blocked_and_delivered_are_sent_to_the_owner_chat_only(self):
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "A-1 needs you: pick a colour"},
                           "A-2": {"status": "running", "repo": "ios"},
                           "A-3": {"status": "delivered", "repo": "ios", "detail": "A-3 delivered https://x/3"}})
        self.passed()
        self.assertEqual(sorted(t for _, t, *_ in self.s.sent),
                         ["PR ready · https://x/3", "needs you · A-1 needs you: pick a colour"])
        self.assertEqual({c for c, *_ in self.s.sent}, {42})

    def test_a_red_or_conflicted_pr_reaches_the_owner_with_its_reason_and_no_button(self):
        """Autopilot changes `detail` once per change of state, so other failing names in `pr_health` send nothing."""
        repo = Path(os.environ["HARNESS_HOME"]) / "repos" / "ios"
        run = repo / "task" / "A-1"
        run.mkdir(parents=True)
        (run / "state.yaml").write_text("ticket: A-1\nstatus: claimed-done\n")
        self.write_autopilot_repo("ios", repo)
        red = {"status": "blocked", "repo": "ios", "detail": "A-1 CI red: unit https://x/1",
               "pr_health": {"health": "red", "failing": ["unit"], "reason": "CI red: unit"}}
        self.set_ledger(**{"A-1": red})
        self.passed()
        self.set_ledger(**{"A-1": {**red, "pr_health": {"health": "red", "failing": ["lint"], "reason": "CI red: lint"}}})
        self.passed()
        self.set_ledger(**{"A-1": {**red, "detail": "A-1 conflicts with main https://x/1"}})
        self.passed()
        self.assertEqual(self.s.sent, [(42, "needs you · A-1 CI red: unit https://x/1", []),
                                       (42, "needs you · A-1 conflicts with main https://x/1", [])])

    def test_delivered_pr_ready_includes_title_needs_you_and_link(self):
        repo = Path(os.environ["HARNESS_HOME"]) / "repos" / "ios"
        self.write_handoff(repo, "A-3", "Nothing needs you. Good to ship.")
        self.write_autopilot_repo("ios", repo)
        self.set_ledger(**{"A-3": {"status": "delivered", "repo": "ios", "title": "Add a greeting screen",
                                   "detail": "A-3 delivered https://x/3"}})
        self.passed()
        self.assertEqual([t for _, t, *_ in self.s.sent],
                         ["PR ready · Add a greeting screen · Nothing needs you. Good to ship. · https://x/3"])

    def test_delivered_without_handoff_omits_needs_you_without_inventing(self):
        repo = Path(os.environ["HARNESS_HOME"]) / "repos" / "ios"
        repo.mkdir(parents=True)
        self.write_autopilot_repo("ios", repo)
        self.set_ledger(**{"A-3": {"status": "delivered", "repo": "ios", "title": "Add a greeting screen",
                                   "detail": "A-3 delivered https://x/3"}})
        self.passed()
        text = self.s.sent[0][1]
        self.assertEqual(text, "PR ready · Add a greeting screen · https://x/3")
        self.assertNotIn("Nothing needs you", text)
        self.assertNotIn("Good to ship", text)

    def test_delivered_with_empty_needs_you_omits_needs_you_without_inventing(self):
        repo = Path(os.environ["HARNESS_HOME"]) / "repos" / "ios"
        self.write_handoff(repo, "A-3", "")
        self.write_autopilot_repo("ios", repo)
        self.set_ledger(**{"A-3": {"status": "delivered", "repo": "ios", "title": "Add a greeting screen",
                                   "detail": "A-3 delivered https://x/3"}})
        self.passed()
        text = self.s.sent[0][1]
        self.assertEqual(text, "PR ready · Add a greeting screen · https://x/3")
        self.assertNotIn("Nothing needs you", text)
        self.assertNotIn("Good to ship", text)
        self.assertNotIn("Decided for you", text)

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
        self.assertEqual([t for _, t, *_ in self.s.sent], ["PR ready · other"])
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

    def test_shadow_is_the_default_safe_config(self):
        cfg = tw.load_config()
        self.assertTrue(cfg["shadow"])
        self.assertFalse(cfg.get("live_reviewed", False))

    def test_live_sends_require_review_gate(self):
        # shadow=false alone must not open the live Telegram path
        self.assertFalse(tw.live_sends_allowed({"shadow": False, "live_reviewed": False}))
        self.assertFalse(tw.live_sends_allowed({"shadow": False}))
        self.assertTrue(tw.live_sends_allowed({"shadow": False, "live_reviewed": True}))
        self.assertFalse(tw.live_sends_allowed({"shadow": True, "live_reviewed": True}))

    def test_main_refuses_live_without_review_and_keeps_fake_sender_on_live(self):
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "x"}})
        cfg_path = tw.tower_dir() / "config.toml"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text("chat_id = 42\nshadow = false\n")
        self.assertEqual(tw.main(["run", "--once"], sender=self.s), 1)
        self.assertEqual(self.s.sent, [])
        cfg_path.write_text("chat_id = 42\nshadow = false\nlive_reviewed = true\n")
        self.assertEqual(tw.main(["run", "--once"], sender=self.s), 0)
        self.assertEqual(len(self.s.sent), 1)
        self.assertEqual(self.s.sent[0][0], 42)

    def test_cost_review_compares_to_writeup_after_a_shadow_week(self):
        d = tw.tower_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "shadow.log").write_text(
            "2026-01-01T00:00:00 would send: needs you · x\n"
            "2026-01-08T00:00:00 would send: slack · #eng: please look\n")
        tw.record_cost("quiet_slack_check")
        tw.record_cost("quiet_slack_check")
        tw.record_cost("slack_draft")
        tw.record_cost("reply")
        review = tw.shadow_cost_review()
        self.assertGreaterEqual(review["shadow_days"], 7.0)
        self.assertEqual(review["would_send_count"], 2)
        self.assertEqual(review["quiet_checks"], 2)
        self.assertEqual(review["slack_drafts"], 1)
        self.assertEqual(review["replies"], 1)
        self.assertAlmostEqual(review["est_quiet_usd"], 2 * tw.WRITEUP_QUIET_SLACK_USD)
        self.assertAlmostEqual(review["est_draft_usd"], tw.WRITEUP_SLACK_DRAFT_USD)
        self.assertAlmostEqual(review["est_reply_usd"], tw.WRITEUP_REPLY_USD)
        self.assertAlmostEqual(review["writeup_budget_usd"],
                               2 * 0.004 + 0.004 + 0.05)
        self.assertTrue(review["week_ok"])
        self.assertTrue(review["cost_ok"])
        self.assertTrue(review["ready"])
        # Haiku draft rate mislabeled as reply fails cost_ok
        (d / "cost.log").write_text(
            "2026-01-01T00:00:00 quiet_slack_check 0.004000\n"
            "2026-01-01T00:00:00 reply 0.004000\n")
        misbill = tw.shadow_cost_review()
        self.assertFalse(misbill["cost_ok"])
        (d / "shadow.log").write_text(
            "2026-01-01T00:00:00 would send: a\n"
            "2026-01-02T00:00:00 would send: b\n")
        (d / "cost.log").write_text("2026-01-01T00:00:00 quiet_slack_check 0.004000\n")
        short = tw.shadow_cost_review()
        self.assertFalse(short["week_ok"])
        self.assertFalse(short["ready"])

    def test_haiku_and_reply_paths_record_writeup_costs(self):
        class Done:
            returncode, stdout = 0, "silent\n"

        sorter = tw.make_haiku_sorter({}, lambda *a, **k: Done())
        self.assertEqual(tw.sort_slack({"text": "noise"}, sorter), "silent")
        costs = (tw.tower_dir() / "cost.log").read_text()
        self.assertIn("quiet_slack_check", costs)
        self.assertIn("0.004", costs)

        class Drafted:
            returncode, stdout = 0, "I'll look.\n"

        draft = tw.draft_slack_reply({"text": "hi"}, tw.make_reply_drafter({}, lambda *a, **k: Drafted()))
        self.assertEqual(draft, "I'll look.")
        costs = (tw.tower_dir() / "cost.log").read_text()
        self.assertIn("slack_draft", costs)
        self.assertNotIn(" reply ", f" {costs} ")

        class Ans:
            returncode, stdout, stderr = 0, "forty-two", ""

        reply = tw.ask_sonnet("why?", {}, run=lambda *a, **k: Ans())
        self.assertEqual(reply, "forty-two")
        costs = (tw.tower_dir() / "cost.log").read_text()
        self.assertRegex(costs, r"\breply\b")
        self.assertIn("0.05", costs)
        self.assertIn("slack_draft", costs)

    def test_chat_id_guard_drops_other_chats(self):
        me = {"id": 42}
        mine = {"message": {"chat": {"id": 42}, "from": me, "text": "hi"}}
        theirs = {"message": {"chat": {"id": 7}, "from": me, "text": "hi"}}
        tap = {"callback_query": {"from": me, "message": {"chat": {"id": 7}}}}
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

    def tap(self, data, chat=42, sender=42):
        return {"update_id": 1, "callback_query": {"data": data, "from": {"id": sender},
                                                   "message": {"chat": {"id": chat}}}}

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
        self.assertEqual([t for _, t, *_ in self.s.sent], ["needs you · x"])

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

        drafter = lambda msg: "draft"
        self.cfg.update(slack_channels=["eng"], slack_interval=0)
        seen = tw.Seen(tw.tower_dir() / "seen.log")
        events = tw.slack_events(self.cfg, FakeSlack(), sorter, seen, drafter=drafter)
        self.assertEqual([e["key"] for e in events], ["slack:eng:2.0"])
        self.assertIn("slack:eng:1.0", seen.keys)
        self.assertNotIn("slack:eng:2.0", seen.keys)  # my_work waits for the send path
        tower = tw.tower_dir()
        self.assertFalse((tower / "slack_inbox").exists())
        self.assertFalse(any(p.name.startswith("slack") and p.suffix in {".json", ".toml", ".md"}
                             for p in tower.iterdir() if p.is_file()))
        # second pull: silent stays checked; my_work still offered until seen after send
        events2 = tw.slack_events(self.cfg, FakeSlack(), sorter, seen, drafter=drafter)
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
        drafter = lambda msg: "draft"
        self.cfg.update(slack_channels=["eng"])
        seen = tw.Seen(tw.tower_dir() / "seen.log")
        events = tw.slack_events(self.cfg, FakeSlack(), sorter, seen, drafter=drafter)
        self.assertEqual(sorted(e["key"] for e in events), ["slack:eng:1.0", "slack:ops:3.0"])

    def test_my_work_slack_survives_to_send_and_mute_channel_filters(self):
        sorter = lambda msg: "my_work" if "please look" in msg["text"] else "silent"
        drafter = lambda msg: "draft"
        self.set_ledger()
        self.cfg.update(slack_channels=["eng", "ops"], slack_interval=0)
        tw.run_pass(self.cfg, self.s, shadow=False, sorter=sorter, drafter=drafter,
                    slack=MemSlack([
                        {"channel": "eng", "ts": "1.0", "text": "noise", "mention": False},
                        {"channel": "eng", "ts": "2.0", "text": "please look", "mention": False},
                        {"channel": "ops", "ts": "3.0", "text": "please look ops", "mention": True},
                    ]))
        self.assertEqual(sorted(t for _, t, *_ in self.s.sent),
                         ["slack · #eng: please look\n---\ndraft: draft",
                          "slack · #ops: please look ops\n---\ndraft: draft"])
        seen = (tw.tower_dir() / "seen.log").read_text()
        self.assertIn("slack:eng:1.0", seen)  # silent checked
        self.assertIn("slack:eng:2.0", seen)  # sent → seen
        # mute ops; a fresh eng my_work still sends, muted channel does not
        tw.append_rule(tw.tower_dir() / "rules.toml", "add", "mute_channel", "ops")
        self.s.sent.clear()
        tw.run_pass(self.cfg, self.s, shadow=False, sorter=sorter, drafter=drafter,
                    slack=MemSlack([
                        {"channel": "eng", "ts": "4.0", "text": "please look again", "mention": False},
                        {"channel": "ops", "ts": "5.0", "text": "please look muted", "mention": True},
                    ]))
        self.assertEqual([t for _, t, *_ in self.s.sent],
                         ["slack · #eng: please look again\n---\ndraft: draft"])
        # shadowed path logs instead of sending
        self.s.sent.clear()
        out = tw.run_pass(self.cfg, self.s, shadow=True, sorter=sorter, drafter=drafter,
                          slack=MemSlack([{"channel": "eng", "ts": "6.0",
                                           "text": "please look shadow", "mention": False}]))
        self.assertEqual(out, ["slack · #eng: please look shadow\n---\ndraft: draft"])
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

    def test_haiku_reply_my_work_with_a_space_counts_as_my_work(self):
        class Done:
            returncode, stdout = 0, "my work\n"

        sorter = tw.make_haiku_sorter({}, lambda *a, **k: Done())
        self.assertEqual(sorter({"text": "please look"}), "my_work")

    def test_slack_pull_waits_for_its_own_cadence(self):
        pulls = []

        class CadenceSlack(MemSlack):
            def pull(self, channels, oldest=None, mention=None):
                pulls.append(list(channels))
                self.msgs = [{"channel": "eng", "ts": f"{len(pulls)}.0",
                              "text": "please look", "mention": False}]
                return list(self.msgs)

        sorter = lambda msg: "my_work"
        drafter = lambda msg: "draft"
        self.set_ledger()
        self.cfg.update(slack_channels=["eng"], slack_interval=900)
        slack = CadenceSlack()
        tw.run_pass(self.cfg, self.s, shadow=False, slack=slack, sorter=sorter,
                    drafter=drafter, now=1_000.0)
        tw.run_pass(self.cfg, self.s, shadow=False, slack=slack, sorter=sorter,
                    drafter=drafter, now=1_100.0)
        self.assertEqual(len(pulls), 1)  # still inside the 15-minute window
        tw.run_pass(self.cfg, self.s, shadow=False, slack=slack, sorter=sorter,
                    drafter=drafter, now=1_000.0 + 900)
        self.assertEqual(len(pulls), 2)
    def msg(self, text, chat=42):
        return {"update_id": 1, "message": {"chat": {"id": chat}, "from": {"id": 42}, "text": text}}

    def test_owner_free_text_is_answered_by_the_readonly_agent(self):
        calls = []

        def fake_ask(text, cfg):
            calls.append((text, cfg["chat_id"]))
            return f"answer:{text}"

        reply = tw.handle_update(self.msg("what is blocked?"), self.cfg, ask=fake_ask)
        self.assertEqual(reply, "answer:what is blocked?")
        self.assertEqual(calls, [("what is blocked?", 42)])

    def test_ask_sonnet_is_a_readonly_agent_session(self):
        calls = []

        class Ans:
            returncode, stdout, stderr = 0, "ok", ""

        def fake_run(cmd, **kw):
            calls.append((cmd, kw))
            return Ans()

        self.assertEqual(tw.ask_sonnet("why?", {}, run=fake_run), "ok")
        cmd, kw = calls[0]
        self.assertIn("--agent", cmd)
        self.assertEqual(cmd[cmd.index("--agent") + 1], "tower-answer")
        self.assertIn("--agents", cmd)
        self.assertIn("--tools", cmd)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(kw["env"].get("HARNESS_TOWER"), "1")
        self.assertTrue((Path(kw["cwd"]) / tw.TOWER_SESSION_MARKER).exists())

    def test_free_text_write_refusal_end_to_end_via_tower_session(self):
        """Ticket 02: Tower selftest proves write refusal through the free-text session path."""
        session = tw.free_text_session()
        event = {"tool_name": "Write", "tool_input": {"file_path": str(session / "x.txt")},
                 "cwd": str(session)}
        env = {**os.environ, "HARNESS_TOWER": "1"}
        p = subprocess.run([sys.executable, "-I", str(GUARD)], input=json.dumps(event),
                           env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("Tower", p.stderr)
        p2 = subprocess.run([sys.executable, "-I", str(GUARD)],
                            input=json.dumps({"tool_name": "Bash",
                                              "tool_input": {"command": "echo hi"},
                                              "cwd": str(session)}),
                            env=env, capture_output=True, text=True)
        self.assertEqual(p2.returncode, 2)
        p3 = subprocess.run([sys.executable, "-I", str(GUARD)],
                            input=json.dumps({"tool_name": "Read",
                                              "tool_input": {"file_path": str(session / "x.txt")},
                                              "cwd": str(session)}),
                            env=env, capture_output=True, text=True)
        self.assertEqual(p3.returncode, 0)

    def test_free_text_from_other_chats_is_dropped(self):
        boom = lambda *a, **k: self.fail("must not ask")  # noqa: E731
        self.assertIsNone(tw.handle_update(self.msg("hi", chat=7), self.cfg, ask=boom))

    def test_slack_and_linear_still_true_rechecks_live_state(self):
        slack = MemSlack([{"channel": "eng", "ts": "1.0", "text": "please look", "mention": False}])
        ev = {"source": "slack", "channel": "eng", "ts": "1.0", "msg_text": "please look"}
        self.assertTrue(tw.still_true(ev, self.ledger, slack=slack))
        slack.msgs[0]["text"] = "edited away"
        self.assertFalse(tw.still_true(ev, self.ledger, slack=slack))
        slack.msgs.clear()
        self.assertFalse(tw.still_true(ev, self.ledger, slack=slack))
        self.assertFalse(tw.still_true(ev, self.ledger, slack=None))

        linear = MemLinear([{"id": "A-9", "title": "Wire it", "state_type": "unstarted"}])
        lev = {"source": "linear", "ticket": "A-9"}
        self.assertTrue(tw.still_true(lev, self.ledger, linear=linear))
        linear.issues[0]["state_type"] = "started"
        self.assertFalse(tw.still_true(lev, self.ledger, linear=linear))
        linear.issues.clear()
        self.assertFalse(tw.still_true(lev, self.ledger, linear=linear))

    def test_my_work_slack_offers_a_run_button(self):
        class FakeSlack:
            def pull(self, channels, oldest=None, mention=None):
                return [{"channel": "eng", "ts": "9.0", "text": "please look at flaky checkout",
                         "mention": False}]

        sorter = lambda msg: "my_work"
        drafter = lambda msg: "I'll look."
        self.cfg.update(slack_channels=["eng"])
        seen = tw.Seen(tw.tower_dir() / "seen.log")
        events = tw.slack_events(self.cfg, FakeSlack(), sorter, seen, drafter=drafter)
        self.assertEqual(len(events), 1)
        labels = [b[0] for b in events[0]["buttons"]]
        self.assertEqual(labels[:2], ["Send", "Don't send"])
        self.assertIn("Run", labels)
        run = next(b for b in events[0]["buttons"] if b[0] == "Run")
        self.assertTrue(run[1].startswith("run|"))
        rid = run[1].split("|", 1)[1]
        self.assertTrue(tw.SAFE.match(rid))
        ask = tw.load_run_ask(rid)
        self.assertEqual(ask["text"], "please look at flaky checkout")
        self.assertEqual(ask["channel"], "eng")

    def test_run_tap_starts_a_hub_task_not_a_build(self):
        hub = Path(os.environ["HARNESS_HOME"]) / "hub"
        (hub / "hub.toml").parent.mkdir(parents=True, exist_ok=True)
        (hub / "hub.toml").write_text("[hub]\n")
        self.cfg["hub_root"] = str(hub)
        rid = tw.store_run_ask({"channel": "eng", "ts": "9.0",
                                "text": "please look at flaky checkout"})
        calls = []

        class Done:
            returncode, stdout = 0, "NEW"

        def fake_run(cmd, **kw):
            calls.append((cmd, kw.get("cwd")))
            return Done()

        reply = tw.handle_update(self.tap(f"run|{rid}"), self.cfg, fake_run)
        self.assertIn("hub task", reply.lower())
        self.assertEqual(len(calls), 1)
        cmd, cwd = calls[0]
        self.assertEqual(Path(cwd), hub)
        self.assertEqual(cmd[2], "new")
        self.assertIn("--kind", cmd)
        self.assertEqual(cmd[cmd.index("--kind") + 1], "investigate")
        self.assertTrue(str(cmd[1]).endswith("hub.py"))
        # a Run tap starts hub new only — never a build skill or Autopilot claim
        self.assertNotIn("build", cmd)
        self.assertNotIn("autopilot.py", " ".join(cmd))
        self.assertNotIn("/harness:build", " ".join(cmd))

    def test_run_tap_ask_with_a_ticket_id_still_starts_a_hub_task(self):
        # hub new rejects slugs that embed tracker ids (ENG-123); Run must still succeed
        hub = Path(os.environ["HARNESS_HOME"]) / "hub"
        (hub / "hub.toml").parent.mkdir(parents=True, exist_ok=True)
        (hub / "hub.toml").write_text("[hub]\n")
        self.cfg["hub_root"] = str(hub)
        rid = tw.store_run_ask({"channel": "eng", "ts": "9.1",
                                "text": "please fix ENG-123 flaky checkout"})
        reply = tw.handle_update(self.tap(f"run|{rid}"), self.cfg)
        self.assertTrue((reply or "").lower().startswith("hub task started:"), reply)
        tasks = list((hub / "tasks").glob("*/state.yaml"))
        self.assertEqual(len(tasks), 1)
        slug = tasks[0].parent.name
        self.assertNotRegex(slug.upper(), r"\b[A-Z][A-Z0-9]+-\d+\b")
        self.assertEqual(slug, "please-fix-eng-flaky")
        self.assertIn("ENG-123", (tasks[0].parent / "inputs.md").read_text())

    def test_linear_new_work_is_notice_only_with_no_run(self):
        linear = MemLinear([{"id": "A-9", "title": "Wire the payment form", "state_type": "unstarted"}])
        seen = tw.Seen(tw.tower_dir() / "seen.log")
        events = tw.linear_events(linear, seen)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["source"], "linear")
        self.assertEqual(events[0]["key"], "linear:A-9")
        self.assertIn("A-9", events[0]["text"])
        self.assertIn("Wire the payment form", events[0]["text"])
        self.assertEqual(events[0]["buttons"], [])
        self.assertFalse(any(label == "Run" for label, _ in events[0]["buttons"]))

        self.set_ledger()
        tw.run_pass(self.cfg, self.s, shadow=False, linear=linear)
        self.assertEqual([t for _, t, buttons in self.s.sent],
                         ["new work · A-9: Wire the payment form"])
        self.assertEqual(self.s.sent[0][2], [])

    def test_linear_never_dispatches_a_run(self):
        linear = MemLinear([{"id": "A-9", "title": "Wire the payment form", "state_type": "unstarted"}])
        boom = lambda *a, **k: self.fail("linear must not start hub or build")  # noqa: E731
        # no Run callback exists for linear notices; a forged tap must not dispatch
        self.cfg["hub_root"] = str(Path(os.environ["HARNESS_HOME"]) / "hub")
        self.assertIsNone(tw.handle_update(self.tap("run|missing"), self.cfg, boom))
        self.set_ledger()
        tw.run_pass(self.cfg, self.s, shadow=False, linear=linear)
        # surviving path is notice text only — never a build/claim command
        self.assertTrue(all("build" not in t.lower() for _, t, _ in self.s.sent))

    def test_my_work_slack_reaches_phone_with_draft_send_buttons(self):
        sorter = lambda msg: "my_work"
        drafter = lambda msg: "I'll look at the flaky checkout."
        self.cfg.update(slack_channels=["eng"], slack_interval=0)
        self.set_ledger()
        slack = MemSlack([{"channel": "eng", "ts": "11.0",
                           "text": "please look at flaky checkout", "mention": False}])
        tw.run_pass(self.cfg, self.s, shadow=False, slack=slack, sorter=sorter, drafter=drafter)
        self.assertEqual(len(self.s.sent), 1)
        chat, text, buttons = self.s.sent[0]
        self.assertEqual(chat, 42)
        self.assertIn("please look at flaky checkout", text)
        self.assertIn("I'll look at the flaky checkout.", text)
        labels = [b[0] for b in buttons]
        self.assertEqual(labels[:2], ["Send", "Don't send"])
        self.assertIn("Run", labels)
        send = next(b for b in buttons if b[0] == "Send")
        nosend = next(b for b in buttons if b[0] == "Don't send")
        self.assertTrue(send[1].startswith("send|"))
        self.assertTrue(nosend[1].startswith("nosend|"))
        self.assertEqual(slack.posts, [])  # draft alone never posts

    def test_send_tap_posts_draft_once_and_dont_send_drops(self):
        slack = MemSlack()
        did = tw.store_draft({"channel": "eng", "ts": "11.0",
                              "draft": "I'll look at the flaky checkout."})
        # without a Send tap, nothing posts
        self.assertEqual(slack.posts, [])
        self.assertIsNotNone(tw.load_draft(did))

        reply = tw.handle_update(self.tap(f"send|{did}"), self.cfg, slack=slack)
        self.assertIn("sent", reply.lower())
        self.assertEqual(slack.posts, [{"channel": "eng",
                                        "text": "I'll look at the flaky checkout.",
                                        "thread_ts": "11.0"}])
        self.assertIsNone(tw.load_draft(did))  # consumed after send

        # a second Send does not post again
        again = tw.handle_update(self.tap(f"send|{did}"), self.cfg, slack=slack)
        self.assertIn("gone", again.lower())
        self.assertEqual(len(slack.posts), 1)

        did2 = tw.store_draft({"channel": "eng", "ts": "12.0", "draft": "skip this one"})
        dropped = tw.handle_update(self.tap(f"nosend|{did2}"), self.cfg, slack=slack)
        self.assertIn("dropped", dropped.lower())
        self.assertIsNone(tw.load_draft(did2))
        self.assertEqual(len(slack.posts), 1)  # Don't send never posts

    def test_nothing_sends_to_slack_without_a_send_tap(self):
        class NoPostSlack(MemSlack):
            def post(self, channel, text, thread_ts=None):
                self.fail("Slack post must not run without a Send tap")

        sorter = lambda msg: "my_work"
        drafter = lambda msg: "draft body"
        self.cfg.update(slack_channels=["eng"], slack_interval=0)
        self.set_ledger()
        slack = NoPostSlack([{"channel": "eng", "ts": "13.0", "text": "please look", "mention": False}])
        tw.run_pass(self.cfg, self.s, shadow=False, slack=slack, sorter=sorter, drafter=drafter)
        # free-text and foreign taps must not post either
        tw.handle_update(self.msg("hi"), self.cfg, ask=lambda *a, **k: "x", slack=slack)
        tw.handle_update(self.tap("send|deadbeef", chat=7), self.cfg, slack=slack)
        tw.handle_update(self.tap("nosend|" + tw.store_draft(
            {"channel": "eng", "ts": "13.0", "draft": "x"})), self.cfg, slack=slack)
        self.assertEqual(slack.posts, [])

    def test_slack_post_refuses_without_an_owner_send_arm(self):
        """Direct Slack.post is the real outward write — it must share the Send gate."""
        slack = MemSlack()
        with self.assertRaisesRegex(RuntimeError, "Send"):
            slack.post("eng", "nope")
        self.assertEqual(slack.posts, [])
        session = tw.arm_slack_send()
        try:
            slack.post("eng", "armed body", thread_ts="1.0")
        finally:
            tw.disarm_slack_send(session)
        self.assertEqual(slack.posts, [{"channel": "eng", "text": "armed body", "thread_ts": "1.0"}])

    def test_mention_and_history_collapse_to_one_channel_id(self):
        # Configured id + mention payload keyed by name used to double-notify.
        self.cfg.update(slack_channels=["C0123ENG1"], slack_mention="U012OWNER")
        events = tw.slack_events(self.cfg, ApiSlack(_eng_api), lambda m: "my_work",
                                 tw.Seen(tw.tower_dir() / "seen.log"), drafter=lambda m: "draft")
        self.assertEqual([e["key"] for e in events], ["slack:C0123ENG1:100.1"])
        self.assertEqual(events[0]["channel"], "eng")
        self.assertIn("#eng:", events[0]["text"])

    def test_a_channel_name_is_resolved_and_the_query_targets_the_mention(self):
        calls = []

        def handler(method, fields):
            calls.append((method, dict(fields)))
            return _eng_api(method, fields)

        tw.tower_dir().mkdir(parents=True, exist_ok=True)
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
                                 tw.Seen(tw.tower_dir() / "seen.log"), drafter=lambda m: "draft")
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
                    sorter=lambda m: "my_work", drafter=lambda m: "draft")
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
                                 tw.Seen(tw.tower_dir() / "seen.log"), drafter=lambda m: "draft")
        self.assertEqual(sorted(e["key"] for e in events),
                         ["slack:C0123ENG1:60.2", "slack:C0123OPS1:50.1"])

    def test_mute_channel_matches_a_channel_id_on_a_normalized_event(self):
        self.set_ledger()
        self.cfg.update(slack_channels=["C0123ENG1"], slack_mention="U012OWNER", slack_interval=0)
        tw.append_rule(tw.tower_dir() / "rules.toml", "add", "mute_channel", "C0123ENG1")
        tw.run_pass(self.cfg, self.s, shadow=False, slack=ApiSlack(_eng_api),
                    sorter=lambda m: "my_work", drafter=lambda m: "draft")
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


class AnswerTap(unittest.TestCase):
    """A tap mints an Owner token and applies its verb, on a real run (gate integrity 11)."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        env = patch.dict(os.environ, self.r.env)
        env.start()
        self.addCleanup(env.stop)
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        home = Path(self.r.env["HARNESS_HOME"]) / "autopilot"
        home.mkdir(parents=True)
        (home / "config.toml").write_text(f'[repos.ios]\npath = "{self.r.main}"\n')
        self.ledger, self.cfg = home / "ledger.json", {"chat_id": 42}

    def wait(self, reason="pick a colour"):
        self.r.h("wait", "ABC-1", "owner", reason)

    def buttons(self, detail=""):
        """What the notice for the blocked ticket carries."""
        reason = self.state("waiting_reason")
        self.ledger.write_text(json.dumps({"tickets": {"ABC-1": {
            "status": "blocked", "repo": "ios", "detail": detail or f"ABC-1 needs you: {reason}"}}}))
        [event] = tw.ledger_events(self.ledger)
        return event["buttons"]

    def tap(self, data, sender=42, run=subprocess.run):
        return tw.handle_update({"update_id": 1, "callback_query": {
            "data": data, "from": {"id": sender}, "message": {"chat": {"id": 42}}}}, self.cfg, run)

    def state(self, key):
        return self.r.h("state", "ABC-1", "--get", key)[1].strip()

    def spent(self):
        return not any(verification.live_tokens(self.r.main, "ABC-1", verb) for verb in ("clear", "another-round"))

    def test_one_tap_clears_the_wait_and_a_second_does_nothing(self):
        self.wait()
        [(label, data)] = self.buttons()
        self.assertEqual(label, "Clear the wait")
        self.assertLessEqual(len(data.encode()), 64)  # Telegram's limit
        self.assertEqual(self.tap(data), "ABC-1: wait cleared")
        self.assertEqual(self.state("waiting"), "")
        self.assertIn("tapped in Tower", (self.r.run_dir / "journal.md").read_text())
        self.assertTrue(self.spent())
        self.assertIn("already answered", self.tap(data))

    def test_an_old_button_does_not_answer_a_new_question(self):
        self.wait()
        [(_, data)] = self.buttons()
        self.wait("may I drop the table?")
        self.assertIn("no longer open", self.tap(data))
        self.assertEqual(self.state("waiting"), "owner")
        self.assertEqual(self.buttons(detail="ABC-1 needs you: pick a colour"), [])  # the notice is about the old one

    def test_only_the_owner_as_sender_can_tap(self):
        self.wait()
        [(_, data)] = self.buttons()
        self.assertIsNone(self.tap(data, sender=7))
        self.assertEqual(self.state("waiting"), "owner")
        self.assertTrue(self.spent())

    def test_a_round_cap_offers_one_more_round_and_never_a_plain_clear(self):
        self.wait("Review round 3 ended with 1 open")
        self.r.force_state(review_cap_head="abc", review_cap_round="3")
        [(label, data)] = self.buttons()
        self.assertEqual(label, "Allow one more round")
        self.assertIn("no longer open", self.tap(data.replace("another-round", "clear")))
        self.assertEqual(self.tap(data), "ABC-1: one more round allowed")
        self.assertEqual((self.state("review_extra"), self.state("waiting")), ("1", ""))

    def test_a_retry_cap_offers_one_more_try(self):
        self.wait("TEST_FAIL 3 in a row")
        self.r.force_state(waiting_cap="TEST_FAIL")
        [(label, data)] = self.buttons()
        self.assertEqual(label, "Allow one more try")
        self.assertEqual(self.tap(data), "ABC-1: wait cleared")
        self.assertEqual(self.state("waiting_cap"), "")

    def test_the_diagnosis_gate_has_no_button(self):
        self.wait("diagnosis")
        self.r.force_state(kind="investigate")
        self.assertEqual(self.buttons(), [])

    def test_autopilot_status_json_has_a_question_exactly_when_tower_has_a_button(self):
        cap = {"review_cap_head": "abc", "review_cap_round": "3"}
        for reason, forced, detail, verb in (
                ("pick a colour", {}, "", "clear"),
                ("pick a colour", {}, "ABC-1 needs you: something older", ""),
                ("pick a colour", {"waiting": "ci"}, "", ""),
                ("TEST_FAIL 3 in a row", {"waiting_cap": "TEST_FAIL"}, "", "clear"),
                ("Review round 3 ended with 1 open", cap, "", "another-round"),
                ("Review round 3 ended with 1 open", {**cap, "review_extra": "1"}, "", ""),
                ("diagnosis", {"kind": "investigate"}, "", ""),
                ("which account?", {"kind": "investigate", "gate": "go"}, "", "clear")):
            with self.subTest(reason=reason, forced=forced, detail=detail):
                self.wait(reason)
                self.r.force_state(**{"waiting_cap": "", "review_cap_head": "", "review_extra": "", "kind": "",
                                      "gate": "", **forced})
                buttons, out = self.buttons(detail), io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(autopilot.main(["status", "--json"]), 0)
                [ticket] = json.loads(out.getvalue())["tickets"]
                asked = ticket.get("question")
                self.assertEqual([(asked["label"], f"own|{asked['verb']}|ABC-1|{asked['mark']}")] if asked else [], buttons)
                self.assertEqual(asked["verb"] if asked else "", verb)

    def test_a_run_cap_is_an_owner_wait_the_run_cannot_lift_and_a_tap_can(self):
        real = autopilot.Real.__new__(autopilot.Real)
        self.assertEqual(real.wait_on_owner(str(self.r.main), "ABC-1", "run cap: tokens"), "")
        self.assertEqual((self.state("waiting"), self.state("waiting_reason")), ("owner", "run cap: tokens"))
        code, said = self.r.h("wait", "ABC-1", "clear")
        self.assertEqual(code, 1)
        self.assertIn("needs an Owner token", said)
        [(label, data)] = self.buttons(detail="ABC-1 needs you: run cap: tokens · 1,200,000 of 1,000,000 tokens")
        self.assertEqual(label, "Clear the wait")
        self.assertEqual(self.tap(data), "ABC-1: wait cleared")
        self.assertEqual(self.state("waiting"), "")
        self.assertIn("NOPE-9", real.wait_on_owner(str(self.r.main), "NOPE-9", "run cap: tokens"))  # why it was refused

    def test_autopilot_counts_the_tokens_of_a_real_run(self):
        real = autopilot.Real.__new__(autopilot.Real)
        self.assertIsNone(real.run_tokens(str(self.r.main), "ABC-1"))
        folder = Path(self.r.env["HARNESS_TRANSCRIPTS"]) / re.sub(r"[^A-Za-z0-9]", "-", str(self.r.main))
        folder.mkdir(parents=True)
        (folder / "s1.jsonl").write_text("\n".join([
            json.dumps({"type": "last-prompt", "lastPrompt": "/harness:build ABC-1 --unattended --contract c"}),
            json.dumps({"message": {"id": "m1", "usage": {"input_tokens": 1, "output_tokens": 20,
                                                          "cache_creation_input_tokens": 300,
                                                          "cache_read_input_tokens": 4000}}})]))
        self.assertEqual(real.run_tokens(str(self.r.main), "ABC-1"), 321)

    CLOSED = "ABC-1: already answered or no longer open"

    def test_a_tap_for_a_run_that_cannot_be_found_is_no_longer_open(self):
        self.wait()
        [(_, data)] = self.buttons()
        self.ledger.write_text('{"tickets": {}}')  # the owner's `reset`
        self.assertEqual(self.tap(data), self.CLOSED)
        self.buttons()
        (self.r.run_dir / "state.yaml").unlink()
        self.assertEqual(self.tap(data), self.CLOSED)

    def test_a_tap_whose_wait_ended_elsewhere_does_not_say_it_cleared_it(self):
        self.wait()
        [(_, data)] = self.buttons()

        def run(*args, **kwargs):
            self.r.force_state(waiting="", waiting_reason="", waiting_since="")
            return subprocess.run(*args, **kwargs)

        self.assertEqual(self.tap(data, run=run), self.CLOSED)
        self.assertTrue(self.spent())

    def test_a_tap_does_not_answer_a_question_asked_while_its_token_is_made(self):
        self.wait("may I rename the column?")
        [(_, data)] = self.buttons()
        mint = tw.owner_token.mint

        def slow(*args):
            self.wait("may I DROP THE TABLE?")
            return mint(*args)

        with patch.object(tw.owner_token, "mint", slow):
            self.assertEqual(self.tap(data), self.CLOSED)
        self.assertEqual((self.state("waiting"), self.state("waiting_reason")), ("owner", "may I DROP THE TABLE?"))
        self.assertTrue(self.spent())

    def test_a_tap_does_not_answer_a_question_asked_while_its_verb_runs(self):
        cap = {"review_cap_head": "abc", "review_cap_round": "3"}
        newer = (f"import sys; sys.path.insert(0, {str(HARNESS.parent)!r}); import core, review_rounds; "
                 "review_rounds.open_cap(core.Run('ABC-1'), 4, 'def', 'ended')")
        for reason, forced, meanwhile, then in (
                ("may I rename the column?", {}, ("wait", "ABC-1", "owner", "may I DROP THE TABLE?"), "may I DROP THE TABLE?"),
                ("Review round 3 ended", cap, ("-c", newer), "Review round 4 ended")):
            with self.subTest(reason):
                self.wait(reason)
                self.r.force_state(**forced)
                [(_, data)] = self.buttons()
                with patch.object(tw, "HARNESS", racing(self.r, *meanwhile)):
                    self.assertEqual(self.tap(data), self.CLOSED)
                self.assertEqual((self.state("waiting"), self.state("waiting_reason")), ("owner", then))
                self.assertEqual(self.state("review_extra"), "")
                self.assertTrue(self.spent())

    def test_a_tap_is_not_told_as_applied_when_the_terminal_answered_a_newer_question(self):
        cap = {"review_cap_head": "abc", "review_cap_round": "3"}
        for verb, reason, forced, newer in (("clear", "may I rename the column?", {}, "may I DROP THE TABLE?"),
                                            ("another-round", "Review round 3 ended", cap, "Review round 4 ended")):
            with self.subTest(verb):
                self.wait(reason)
                self.r.force_state(**forced)
                [(_, data)] = self.buttons()
                with patch.object(tw, "HARNESS", racing(self.r, *asks_again(verb), first=True)):
                    self.assertEqual(self.tap(data), self.CLOSED)
                self.assertEqual((self.state("waiting"), self.state("waiting_reason"), self.state("review_extra")),
                                 ("owner", newer, ""))
                [token] = verification.live_tokens(self.r.main, "ABC-1", verb)  # the owner's own, for the newer question
                self.assertEqual(token["details"]["words"], "yes in a terminal")
                verification.spend(self.r.main, token)

    def test_a_tap_gives_up_when_another_answer_hangs(self):
        self.wait()
        [(_, data)] = self.buttons()
        with verification.one_answer(self.r.main, "ABC-1"), patch.object(verification, "ANSWER_WAIT", 0.2):
            self.assertEqual(self.tap(data), "ABC-1: failed: another answer to this ticket is being given")
        self.assertEqual(self.tap(data), "ABC-1: wait cleared")

    def test_a_tap_whose_verb_fails_leaves_no_token(self):
        self.wait()
        [(_, data)] = self.buttons()
        with patch.object(tw, "HARNESS", Path("/nowhere/harness.py")):
            self.assertIn("failed", self.tap(data))
        self.assertEqual(self.state("waiting"), "owner")
        self.assertTrue(self.spent())


class Killed(BaseException):
    """The process dies here: no `except Exception` sees it."""


class FakeTelegram(Sender):
    """Keeps updates as Telegram does: an offset confirms everything before it, and the rest comes again."""

    def __init__(self):
        super().__init__()
        self.queue, self.next_id, self.offsets = [], 100, []

    def add(self, update):
        self.queue.append({**update, "update_id": self.next_id})
        self.next_id += 1

    def tap(self, data, sender=42, chat=42):
        self.add({"callback_query": {"data": data, "from": {"id": sender}, "message": {"chat": {"id": chat}}}})

    def updates(self, offset):
        self.offsets.append(offset)
        self.queue = [u for u in self.queue if u["update_id"] >= offset]
        return self.queue[:2]  # a small page, so a queue takes more than one call

    def last(self):
        return self.sent[-1][1]

    def button(self, label):
        """The data of a button on the last message that had any."""
        return dict(next(b for _, _, b in reversed(self.sent) if b))[label]


class OneTower(unittest.TestCase):
    """One Tower, the owner's own taps, each handled once (gate integrity 14). Fakes only."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"HARNESS_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.tg, self.slack, self.now = FakeTelegram(), MemSlack(), 1_000_000.0
        self.cfg = {"chat_id": 42, "interval": 60}

    def start(self, polled=True):
        """A Tower that has just started; `polled` when its first look at the queue is over."""
        taps = tw.Taps(self.cfg, self.tg, self.slack, clock=lambda: self.now)
        taps.recover()
        if polled:
            taps.poll()
        return taps

    def draft(self, text="I'll look."):
        return tw.store_draft({"channel": "eng", "ts": "11.0", "draft": text})

    def failing(self, error):
        """Slack takes the post, and then the answer is lost to `error`."""
        def post(channel, text, thread_ts=None):
            MemSlack.post(self.slack, channel, text, thread_ts)
            raise error
        return patch.object(self.slack, "post", post)

    def crash_in_send(self):
        did, taps = self.draft(), self.start()
        self.tg.tap(f"send|{did}")
        with self.failing(Killed()), self.assertRaises(Killed):
            taps.poll()
        self.assertEqual(len(self.slack.posts), 1)
        return did

    # ------------------------------------------------ one Tower

    def test_a_second_run_exits_2_while_the_first_holds_the_lock(self):
        d = tw.tower_dir()
        d.mkdir(parents=True)
        (d / "config.toml").write_text("chat_id = 42\nshadow = false\nlive_reviewed = true\n")
        codes = []

        class First(Sender):
            def updates(self, offset):  # the first Tower is in its pass here
                codes.append(tw.main(["run", "--once"], sender=Sender(), token_lookup=lambda: ""))
                codes.append(tw.main(["run", "--once", "--shadow"], sender=Sender(), token_lookup=lambda: ""))
                return []

        with patch.dict(os.environ), patch("sys.stderr"):
            os.environ.pop("TOWER_SLACK_TOKEN", None)
            self.assertEqual(tw.main(["run", "--once"], sender=First(), token_lookup=lambda: ""), 0)
            self.assertEqual(codes, [2, 2])
            self.assertEqual(tw.main(["run", "--once"], sender=Sender(), token_lookup=lambda: ""), 0)  # it let go

    # ------------------------------------------------ the owner only

    def test_another_sender_in_the_owners_chat_does_nothing(self):
        taps, did = self.start(), self.draft()
        for data in (f"send|{did}", f"nosend|{did}", "rule|add|mute_repo|ios"):
            self.tg.tap(data, sender=7)
        self.tg.add({"message": {"chat": {"id": 42}, "from": {"id": 7}, "text": "what is blocked?"}})
        with patch.object(tw, "ask_sonnet", side_effect=AssertionError("must not ask")):
            for _ in range(3):
                taps.poll()
        self.assertEqual((self.tg.queue, self.tg.sent, self.slack.posts), ([], [], []))
        self.assertIsNotNone(tw.load_draft(did))
        self.assertEqual(tw.read_rules(tw.tower_dir() / "rules.toml"), [])

    def test_in_a_group_no_tap_counts_and_check_says_so(self):
        self.cfg["chat_id"] = -100
        taps, did = self.start(), self.draft()
        self.tg.tap(f"send|{did}", chat=-100)
        self.tg.tap(f"send|{did}", chat=-100, sender=-100)  # not even a sender Telegram never has
        taps.poll()
        self.assertEqual((self.slack.posts, self.tg.sent), ([], []))
        (tw.tower_dir() / "config.toml").write_text("chat_id = -100\n")
        with patch.dict(os.environ, {"TOWER_BOT_TOKEN": "fake"}), patch("builtins.print") as out:
            self.assertEqual(tw.main(["check"]), 0)
        self.assertIn("taps: off", out.call_args[0][0])

    # ------------------------------------------------ the place in the stream

    def test_the_place_is_kept_across_a_restart_and_an_old_send_is_not_replayed(self):
        taps, did = self.start(), self.draft()
        self.tg.tap(f"send|{did}")
        taps.poll()
        self.assertEqual(len(self.slack.posts), 1)
        self.assertEqual(len(self.tg.queue), 1)  # not confirmed yet: Telegram would give it again
        said = len(self.tg.sent)
        self.start()
        self.assertEqual(self.tg.offsets[-1], 101)
        self.assertEqual((len(self.slack.posts), len(self.tg.sent)), (1, said))

    def test_every_other_tap_made_while_tower_was_off_counts_once(self):
        self.start()
        for repo in ("ios", "api", "web"):
            self.tg.tap(f"rule|add|mute_repo|{repo}")
        self.start()
        self.start()
        self.assertEqual([r["value"] for r in tw.read_rules(tw.tower_dir() / "rules.toml")], ["ios", "api", "web"])
        self.assertEqual(len(self.tg.sent), 3)

    def test_an_old_place_is_not_used_because_telegram_may_count_from_anywhere(self):
        taps = self.start()
        self.tg.tap("rule|add|mute_repo|ios")
        taps.poll()
        taps.poll()
        self.now += 8 * 24 * 3600
        self.tg.next_id = 5
        self.tg.tap("rule|add|mute_repo|api")
        self.start()
        self.assertEqual(len(tw.read_rules(tw.tower_dir() / "rules.toml")), 2)

    def test_a_tap_lost_to_a_crash_is_not_repeated_and_the_owner_hears_of_it(self):
        taps = self.start()
        self.tg.tap("rule|add|mute_repo|ios")
        self.tg.tap("rule|add|mute_repo|api")
        with patch.object(tw, "handle_rule_tap", side_effect=Killed), self.assertRaises(Killed):
            taps.poll()
        self.start()
        self.assertEqual([r["value"] for r in tw.read_rules(tw.tower_dir() / "rules.toml")], ["api"])
        self.assertIn("send it again", self.tg.sent[0][1])
        said = len(self.tg.sent)
        self.start()
        self.assertEqual(len(self.tg.sent), said)  # said once

    # ------------------------------------------------ Send

    def test_a_posted_draft_never_posts_again_even_when_it_is_drafted_again(self):
        taps, did = self.start(), self.draft()
        self.tg.tap(f"send|{did}")
        self.tg.tap(f"send|{did}")
        taps.poll()
        self.assertEqual(self.draft(), did)  # the same reply to the same message
        self.tg.tap(f"send|{did}")
        taps.poll()
        self.assertEqual(self.tg.last(), "draft already gone")
        self.assertEqual(len(self.slack.posts), 1)

    def test_a_send_tapped_while_tower_was_off_asks_again_each_time(self):
        self.start()
        did = self.draft()
        self.tg.tap(f"send|{did}")
        self.tg.tap(f"send|{did}")  # twice, in one queue
        self.tg.tap(f"send|{did}")
        self.start()
        self.assertEqual(self.slack.posts, [])
        self.assertIn("Tower was off", self.tg.last())
        self.tg.tap(self.tg.button("Send"))
        taps = self.start()  # off again before that tap arrived
        self.assertEqual(self.slack.posts, [])
        self.tg.tap(self.tg.button("Send"))
        taps.poll()
        self.assertEqual(len(self.slack.posts), 1)

    def test_a_long_gap_between_polls_counts_as_off_and_the_interval_does_not(self):
        self.cfg["interval"] = 3600
        taps, did = self.start(), self.draft()
        self.now += 3600 + tw.LATE_AFTER + 1
        self.tg.tap(f"send|{did}")
        taps.poll()
        self.assertEqual(self.slack.posts, [])
        self.now += 3600
        self.tg.tap(f"send|{did}")
        taps.poll()
        self.assertEqual(len(self.slack.posts), 1)

    def test_after_a_crash_in_send_tower_asks_and_posts_nothing_until_a_tap(self):
        did = self.crash_in_send()
        tw.arm_slack_send()  # a killed process never disarms the gate
        taps = self.start()
        self.assertFalse(tw.slack_send_armed())
        self.assertEqual(len(self.tg.sent), 1)
        self.assertIn("may already be in Slack", self.tg.last())
        self.assertEqual([b[0] for b in self.tg.sent[0][2]], ["Send again", "Drop"])
        taps = self.start()
        self.assertEqual(len(self.tg.sent), 1)  # asked once, not at every start
        self.tg.tap(f"send|{did}")  # the first notice's button is not an answer to this
        taps.poll()
        self.assertEqual(len(self.slack.posts), 1)
        self.assertIn("may already be in Slack", self.tg.last())
        again = self.tg.button("Send again")
        self.assertLessEqual(len(again.encode()), 64)  # Telegram's limit
        self.tg.tap(again)
        self.tg.tap(again)
        taps.poll()
        taps.poll()
        self.assertEqual(len(self.slack.posts), 2)
        self.assertEqual(self.tg.last(), "draft already gone")

    def test_drop_ends_a_send_in_doubt(self):
        did = self.crash_in_send()
        taps = self.start()
        self.tg.tap(self.tg.button("Drop"))
        self.tg.tap(f"send|{did}")
        taps.poll()
        self.assertEqual((self.tg.last(), len(self.slack.posts)), ("draft already gone", 1))

    def test_send_again_answers_for_one_attempt_and_not_when_late(self):
        self.crash_in_send()
        taps = self.start()
        again = self.tg.button("Send again")
        self.tg.tap(again)
        self.start()  # off when it was tapped
        self.assertEqual(len(self.slack.posts), 1)
        taps = self.start()
        self.tg.tap(again)
        self.tg.tap(again)
        with self.failing(TimeoutError("timed out")):
            taps.poll()
        self.assertEqual(len(self.slack.posts), 2)  # the second tap was about the attempt before
        self.assertNotEqual(self.tg.button("Send again"), again)

    def test_a_lost_answer_asks_and_a_plain_refusal_keeps_the_draft(self):
        def http(code):
            return urllib.error.HTTPError("https://slack.invalid", code, "x", {}, None)

        unsure = [TimeoutError("timed out"), ConnectionResetError(), http(503), urllib.error.URLError(TimeoutError()),
                  tw.SlackRefused("slack chat.postMessage: fatal_error")]
        refused = [tw.SlackRefused("slack chat.postMessage: channel_not_found"), http(429),
                   urllib.error.URLError(ConnectionRefusedError())]
        taps = self.start()
        for i, error in enumerate(unsure + refused):
            with self.subTest(error=repr(error)):
                self.slack.posts.clear()
                did = self.draft(f"reply {i}")
                self.tg.tap(f"send|{did}")
                with self.failing(error):
                    taps.poll()
                self.assertIn("may already be" if error in unsure else "send failed", self.tg.last())
                self.tg.tap(f"send|{did}")
                taps.poll()
                self.assertEqual(len(self.slack.posts), 1 if error in unsure else 2)

if __name__ == "__main__":
    unittest.main()
