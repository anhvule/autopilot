"""At a token cap the owner can give a run half as much again, once (run-cap-and-day-ceiling 05)."""
import contextlib
import io
import json
import sys
import time
import unittest
from unittest import mock

from support import HARNESS, PLUGIN, Repo

import test_standing as standing  # as a module: a test class imported by name would run here again

sys.path.insert(0, str(PLUGIN / "autopilot"))
sys.path.insert(0, str(HARNESS.parent))
import autopilot as ap  # noqa: E402
import verification  # noqa: E402

CAP, RAISED = 1_000_000, 1_500_000
GO_ON = "/harness:build ABC-1 --unattended --answered"
CLEAR = {"verb": "clear", "label": "Clear the wait", "means": "The run goes on past this cap. Its other cap still holds."}


class Deps(standing.Deps):
    used = 0

    def run_tokens(self, path, ticket): return self.used
    def head(self): return ""


class CapRaise(standing.Watched, unittest.TestCase):
    """A run that Autopilot drives, on a real harness. Only its tokens, its window and GitHub are fakes."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        self.watch()
        self._d = Deps(self)
        self.caps(f"token_cap = {CAP}\nhours_cap = 0")

    def caps(self, lines):
        (ap.home() / "config.toml").write_text(
            f'owner = "me"\n[repos.ios]\npath = "{self.r.main}"\nprefix = "ABC"\n{lines}\n')

    def at(self, used):
        """A pass finds that the run has used this much. Gives the ticket of the status."""
        self._d.used = used
        self._d.terminal.sent.clear()
        return self.once()

    def record(self):
        return json.loads((ap.home() / "ledger.json").read_text())["tickets"]["ABC-1"]

    def call(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return ap.main(list(argv)), out.getvalue()

    def answer(self, mark):
        (self.r.run_dir / ".lock").unlink(missing_ok=True)  # the owner's channel is not under the run
        return self.call("answer", "ABC-1", "--question", mark, "--via", "roci")

    def waits(self):
        return self.r.h("state", "ABC-1", "--get", "waiting")[1].strip()

    def raise_of(self, found):
        return next((q for q in found.get("questions", []) if q["verb"] == "raise"), None)

    def refused(self, result, *says):
        code, out = result
        self.assertNotEqual(code, 0, out)
        for text in says:
            self.assertIn(text, out)

    def test_half_as_much_again_then_the_warning_then_the_last_stop(self):
        found = self.at(CAP)
        self.assertEqual(found["status"], "blocked")
        self.assertEqual([q["verb"] for q in found["questions"]], ["clear", "raise"])
        more = self.raise_of(found)
        self.assertEqual(set(more), {"mark", "label", "verb", "means"})
        self.assertEqual(more["label"], "Give it half as much again")
        for text in ("1,000,000", "1,500,000", "once"):
            self.assertIn(text, more["means"])
        self.assertNotIn("extend", found["happened"])

        code, out = self.answer(more["mark"])
        self.assertEqual(code, 0, out)
        self.assertIn("1,500,000", out)
        self.assertEqual(self.waits(), "")
        self.assertIn("answered through roci", (self.r.run_dir / "journal.md").read_text())

        found = self.at(CAP)
        self.assertEqual((found["status"], self._d.terminal.sent), ("running", [GO_ON]))
        self.assertEqual((found["cap"]["tokens"], found["cap"]["from"]), (RAISED, "extended"))
        self.at(1_049_999)
        self.assertEqual(self._d.terminal.sent, [])
        found = self.at(1_050_000)  # 70% of the new cap
        self.assertEqual((len(self._d.terminal.sent), found["warned"]), (1, True))
        self.assertEqual(self.at(RAISED - 1)["status"], "running")

        found = self.at(RAISED)
        self.assertEqual(found["status"], "blocked")
        self.assertEqual([q["verb"] for q in found["questions"]], ["clear"])
        self.assertEqual({k: v for k, v in found["question"].items() if k != "mark"}, CLEAR)
        self.assertEqual(found["questions"], [found["question"]])
        self.assertIn("autopilot extend ABC-1 --tokens <n>", found["happened"])

    def test_a_reader_of_question_only_sees_what_it_saw_and_its_tap_clears(self):
        found = self.at(CAP)
        self.assertEqual({k: v for k, v in found["question"].items() if k != "mark"}, CLEAR)
        self.assertEqual(found["questions"][0], found["question"])
        self.assertNotEqual(found["question"]["mark"], self.raise_of(found)["mark"])
        self.assertEqual(found["happened"], "The run reached its run cap for tokens, so it was told to stop")
        code, out = self.answer(found["question"]["mark"])
        self.assertEqual((code, out), (0, "ABC-1: wait cleared\n"))
        found = self.at(CAP * 9)
        self.assertEqual((found["status"], found["cap"]["tokens"]), ("running", CAP))  # past this cap for good

    def test_one_of_the_two_answers_makes_the_other_too_late(self):
        for first, second in ((0, 1), (1, 0)):
            with self.subTest(first):
                self.setUp()
                marks = [q["mark"] for q in self.at(CAP)["questions"]]
                self.assertEqual(self.answer(marks[first])[0], 0)
                self.assertEqual(self.answer(marks[second])[0], ap.TOO_LATE)
                self.assertEqual(self.answer(marks[first])[0], ap.TOO_LATE)

    def test_from_a_terminal(self):
        self.at(CAP)
        code, out = self.r.token("raise")
        self.assertEqual(code, 0, out)
        for text in ("run cap: tokens", "1,000,000", "1,500,000", "harness owner ABC-1 raise"):
            self.assertIn(text, out)
        code, out = self.r.h("owner", "ABC-1", "raise")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.waits(), "")
        self.assertEqual(self.at(CAP)["cap"]["tokens"], RAISED)

    def test_a_second_raise_is_refused_and_names_extend(self):
        self.at(CAP)
        self.assertEqual(self.r.owner("raise")[0], 0)
        self.at(CAP)
        self.at(RAISED)
        for result in (self.r.token("raise"), self.r.h("owner", "ABC-1", "raise")):
            self.refused(result, "once", "autopilot extend ABC-1 --tokens <n>")
        self.assertEqual(self.waits(), "owner")
        self.assertEqual(verification.live_tokens(self.r.main, "ABC-1", "raise"), [])

    def test_a_run_cannot_raise_its_own_cap(self):
        self.at(CAP)
        self.refused(self.r.h("owner", "ABC-1", "raise"), "needs an Owner token")
        self.r.h("heartbeat", "ABC-1")
        self.r.env["CLAUDECODE"] = "1"
        self.refused(self.r.h("owner-token", "ABC-1", "raise"), "the run cannot answer for the owner")
        self.assertEqual((self.waits(), self.at(CAP)["cap"]["tokens"]), ("owner", CAP))

    def test_only_at_a_token_cap(self):
        self.refused(self.r.token("raise"), "token cap")
        self.r.h("wait", "ABC-1", "owner", "pick a colour")
        self.refused(self.r.token("raise"), "token cap")
        self.refused(self.r.h("owner", "ABC-1", "raise"), "token cap")
        found = self.at(0)
        self.assertEqual((found["status"], "questions" in found), ("blocked", False))

    def test_at_an_hours_cap_nothing_changes(self):
        self.caps("token_cap = 0\nhours_cap = 1")
        self.keep(status="running", detail="ABC-1 running", claimed_at=0, usage={"seconds": 3600, "seen": time.time()})
        found = self.at(CAP)
        self.assertEqual((found["status"], found["detail"][:32]), ("blocked", "ABC-1 needs you: run cap: hours "))
        self.assertNotIn("questions", found)
        self.assertEqual({k: v for k, v in found["question"].items() if k != "mark"}, CLEAR)
        for result in (self.r.token("raise"), self.r.h("owner", "ABC-1", "raise")):
            self.refused(result, "token cap")
        self.assertEqual(self.waits(), "owner")

    def test_a_raise_that_would_stop_the_run_again_at_once_is_not_offered(self):
        found = self.at(RAISED)  # far past the cap between two passes
        self.assertEqual([q["verb"] for q in found["questions"]], ["clear"])
        self.assertIn("autopilot extend ABC-1 --tokens <n>", found["happened"])
        self.refused(self.r.token("raise"), "1,500,000", "autopilot extend ABC-1 --tokens <n>")
        found = self.at(RAISED - 1)
        self.assertEqual(found["status"], "blocked")

    def test_a_cap_the_owner_has_raised_further_is_not_lowered(self):
        self.at(CAP)
        self.assertEqual(self.call("extend", "ABC-1", "--tokens", "3000000")[0], 0)
        self.assertEqual([q["verb"] for q in standing.shown()["tickets"][0]["questions"]], ["clear"])
        self.refused(self.r.token("raise"), "3,000,000")

    def test_a_higher_cap_of_the_repo_or_none_wins(self):
        for lines, cap in ((f"token_cap = {2 * CAP}\nhours_cap = 0", 2 * CAP), ("token_cap = 0\nhours_cap = 9", None)):
            with self.subTest(lines):
                self.setUp()
                self.at(CAP)
                self.assertEqual(self.r.owner("raise")[0], 0)
                self.caps(lines)
                found = self.at(RAISED)
                self.assertEqual((found["status"], found["cap"].get("tokens")), ("running", cap))

    def test_extend_right_after_a_raise_knows_the_raised_cap(self):
        self.at(CAP)
        self.assertEqual(self.r.owner("raise")[0], 0)
        self.refused(self.call("extend", "ABC-1", "--tokens", "1200000"), "1,500,000 already")
        self.assertEqual(self.call("extend", "ABC-1", "--tokens", "1600000")[0], 0)
        self.assertEqual(self.at(RAISED)["cap"]["tokens"], 1_600_000)

    def test_a_computed_cap_is_raised_too(self):
        self.caps("hours_cap = 0")
        with mock.patch.object(Deps, "finished_tokens", lambda *a: [("", 500_000)] * 3):
            self.at(CAP)
            self.assertEqual(self.r.owner("raise")[0], 0)
            self.assertEqual(self.at(CAP)["status"], "running")
            self.assertEqual(self.record()["extended"], {"tokens": RAISED})
            self.assertEqual(self.at(RAISED)["status"], "blocked")

    def test_a_pass_that_dies_after_the_raise_loses_nothing(self):
        self.at(CAP)
        before = (ap.home() / "ledger.json").read_bytes()
        self.assertEqual(self.r.owner("raise")[0], 0)
        self.at(CAP)
        (ap.home() / "ledger.json").write_bytes(before)  # as if it had not been saved
        found = self.at(CAP + 1)
        self.assertEqual((found["status"], found["cap"]["tokens"]), ("running", RAISED))

    def test_a_run_that_rewrites_when_it_started_keeps_its_raise_and_gets_no_second(self):
        self.at(CAP)
        self.assertEqual(self.r.owner("raise")[0], 0)
        self.r.force_state(started="2030-01-01T00:00:00+00:00")  # a run can write its own state file
        found = self.at(CAP)
        self.assertEqual((found["status"], found["cap"]["tokens"]), ("running", RAISED))  # no way past the cap for good
        found = self.at(RAISED)
        self.assertEqual(found["status"], "blocked")
        self.assertEqual([q["verb"] for q in found["questions"]], ["clear"])
        self.assertIn("autopilot extend ABC-1 --tokens <n>", found["happened"])
        for result in (self.r.token("raise"), self.r.h("owner", "ABC-1", "raise")):
            self.refused(result, "once", "autopilot extend ABC-1 --tokens <n>")
        self.assertEqual(self.waits(), "owner")

    def test_when_it_started_is_rewritten_after_the_ledger_has_the_raise(self):
        self.at(CAP)
        self.assertEqual(self.r.owner("raise")[0], 0)
        self.at(CAP)
        self.r.force_state(started="2030-01-01T00:00:00+00:00")
        found = self.at(RAISED)
        self.assertEqual([q["verb"] for q in found["questions"]], ["clear"])
        self.refused(self.r.token("raise"), "once")

    def test_a_raise_kept_by_an_older_version_still_reads(self):
        self.at(CAP)
        verification._write(self.r.main, verification._raise_path(self.r.main, "ABC-1"), {  # as 0.7.116 wrote it
            "kind": "cap-raise", "ticket": "ABC-1", "run": "2026-12-31T08:00:00+00:00", "cap": RAISED})
        self.assertEqual(verification.raised_cap(self.r.main, "ABC-1"), RAISED)
        self.assertEqual(self.at(CAP)["cap"]["tokens"], RAISED)

    def test_a_later_run_of_the_ticket_has_its_own_and_only_autopilot_starts_one(self):
        self.at(CAP)
        self.assertEqual(self.r.owner("raise")[0], 0)
        self.at(CAP)
        self._d.new_run(str(self.r.main), "ABC-1")  # what a pass does when it claims the ticket for a new run
        self.assertEqual(verification.raised_cap(self.r.main, "ABC-1"), 0)
        self._d.new_run(str(self.r.main), "ABC-1")  # and with none kept
        self.keep(status="running", detail="ABC-1 running", claimed_at=0)
        found = self.at(CAP)
        self.assertEqual((found["cap"]["tokens"], [q["verb"] for q in found["questions"]]), (CAP, ["clear", "raise"]))

    def test_a_raise_that_was_changed_by_hand_is_none(self):
        self.at(CAP)
        self.assertEqual(self.r.owner("raise")[0], 0)
        path = verification._raise_path(self.r.main, "ABC-1")
        path.write_text(path.read_text().replace(str(RAISED), str(9 * RAISED)))
        self.assertEqual(verification.raised_cap(self.r.main, "ABC-1"), 0)

    def test_a_question_asked_while_the_raise_is_applied_stays_open(self):
        mark = self.raise_of(self.at(CAP))["mark"]
        self.r.h("wait", "ABC-1", "owner", "may I drop the table?")
        self.assertEqual(self.answer(mark)[0], ap.TOO_LATE)
        self.assertEqual(self.waits(), "owner")
        self.assertEqual(verification.live_tokens(self.r.main, "ABC-1", "raise"), [])

    def test_a_run_answered_while_the_status_is_read_ends_no_status(self):
        self.at(CAP)
        real, reads = ap.owner_token.waiting_run, []

        def moving(*args):
            """The first read of the run finds it at work again, and the later ones still at its cap."""
            reads.append(1)
            r, state = real(*args)
            return (r, ap.core.State()) if len(reads) == 1 else (r, state)

        with mock.patch.object(ap.owner_token, "waiting_run", moving):
            [found] = standing.shown()["tickets"]
        self.assertEqual(found["status"], "blocked")

    def test_the_skill_describes_it(self):
        doc = (PLUGIN / "skills" / "autopilot" / "SKILL.md").read_text()
        for text in ("`questions`", "harness owner-token <T> raise", "harness owner <T> raise"):
            self.assertIn(text, doc)


if __name__ == "__main__":
    unittest.main()
