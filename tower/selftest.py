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
        self.assertEqual(sorted(t for _, t in self.s.sent),
                         ["PR ready · https://x/3", "needs you · A-1 needs you: pick a colour"])
        self.assertEqual({c for c, _ in self.s.sent}, {42})

    def test_delivered_pr_ready_includes_title_handoff_verdict_and_link(self):
        repo = Path(os.environ["HARNESS_HOME"]) / "repos" / "ios"
        self.write_handoff(repo, "A-3", "Nothing needs you. Good to ship.")
        self.write_autopilot_repo("ios", repo)
        self.set_ledger(**{"A-3": {"status": "delivered", "repo": "ios", "title": "Add a greeting screen",
                                   "detail": "A-3 delivered https://x/3"}})
        self.passed()
        self.assertEqual([t for _, t in self.s.sent],
                         ["PR ready · Add a greeting screen · Nothing needs you. Good to ship. · https://x/3"])

    def test_delivered_without_handoff_omits_verdict_without_inventing(self):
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

    def msg(self, text, chat=42):
        return {"update_id": 1, "message": {"chat": {"id": chat}, "text": text}}

    def test_owner_free_text_is_answered_by_the_readonly_agent(self):
        calls = []

        def fake_ask(text, cfg):
            calls.append((text, cfg["chat_id"]))
            return f"answer:{text}"

        reply = tw.handle_update(self.msg("what is blocked?"), self.cfg, ask=fake_ask)
        self.assertEqual(reply, "answer:what is blocked?")
        self.assertEqual(calls, [("what is blocked?", 42)])

    def test_free_text_from_other_chats_is_dropped(self):
        boom = lambda *a, **k: self.fail("must not ask")  # noqa: E731
        self.assertIsNone(tw.handle_update(self.msg("hi", chat=7), self.cfg, ask=boom))


if __name__ == "__main__":
    unittest.main()
