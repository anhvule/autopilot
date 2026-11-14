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
    def send(self, chat, text): self.sent.append((chat, text))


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
        self.set_ledger(**{"A-1": {"status": "blocked", "repo": "ios", "detail": "x"},
                           "A-2": {"status": "blocked", "repo": "api", "detail": "pick a colour"},
                           "A-3": {"status": "blocked", "repo": "api", "detail": "other"}})
        self.passed()
        self.assertEqual([t for _, t in self.s.sent], ["needs you · other"])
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

    def test_invalid_rule_kind_is_refused(self):
        with self.assertRaises(ValueError):
            tw.append_rule(tw.tower_dir() / "rules.toml", "add", "mute_everything", "x")


if __name__ == "__main__":
    unittest.main()
