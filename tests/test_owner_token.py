"""Gate integrity 11: only the owner answers for the owner. Each owner verb needs an Owner token (ADR 0007)."""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from support import HARNESS, Repo
from test_harness import AUTH_INTENT, LifecycleBase, contract_of

sys.path.insert(0, str(HARNESS.parent))
import core  # noqa: E402
import owner_token  # noqa: E402
import verification  # noqa: E402

MINUTE = 60 * 10 ** 9


def snapshot(folder: Path) -> dict:
    """Every file the run has, less the lock a command touches."""
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file() and p.name != ".lock"}


class Tokens(LifecycleBase):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {k: self.r.env[k] for k in ("HARNESS_HOME", "PATH")})
        env.start()
        self.addCleanup(env.stop)
        self.start()

    def wait(self, reason="pick a colour"):
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", reason)[0], 3)

    def clear(self, *words):
        return self.r.h("wait", "ABC-1", "clear", *words)

    def waiting(self):
        return self.r.h("state", "ABC-1", "--get", "waiting")[1].strip()

    def refused(self, result, why="needs an Owner token"):
        code, out = result
        self.assertEqual(code, 1, out)
        self.assertIn(why, out)

    def mint(self, verb="clear", *args):
        code, out = self.r.token(verb, *args)
        self.assertEqual(code, 0, out)
        return verification.live_tokens(self.r.main, "ABC-1", verb)[0]

    def test_no_owner_verb_works_without_a_token_or_changes_anything(self):
        r = self.r
        (r.run_dir / "intent.md").write_text(AUTH_INTENT)
        self.wait("TEST_FAIL 3 in a row")
        r.force_state(waiting_cap="TEST_FAIL", review_cap_head="abc", review_cap_round="3", kind="investigate", lane="full")
        (r.run_dir / "verify" / "flaky.jsonl").write_text(
            json.dumps({"test": "", "where": "A1", "cmd": "make t", "build": "b" * 40, "at": "x"}) + "\n")
        before = snapshot(r.run_dir)
        for args in (("owner", "ABC-1", "go", "yes"), ("owner", "ABC-1", "redirect", "look again"),
                     ("owner", "ABC-1", "stop", "no"), ("owner", "ABC-1", "another-round", "one more"),
                     ("owner", "ABC-1", "fix", "broken", "--layer", "review"),
                     ("owner", "ABC-1", "device-result", "A2", "pass", "--note", "seen"),
                     ("owner", "ABC-1", "waive", "A2", "no phone"),
                     ("owner", "ABC-1", "accept-retry-pass", "make t", "--build", "b" * 12, "--note", "ok"),
                     ("wait", "ABC-1", "clear"), ("wait", "ABC-1", "clear", "the owner said so")):
            with self.subTest(args):
                self.refused(r.h(*args))
                self.assertEqual(snapshot(r.run_dir), before)
        r.force_state(kind="")  # an investigate run is always full
        self.refused(r.h("lane", "ABC-1", "--touches", "ui"))

    def test_a_token_works_once(self):
        self.wait()
        token = self.mint("clear", "blue")
        self.assertEqual(self.clear()[0], 0)
        self.assertEqual(self.waiting(), "")
        self.assertIn("Owner: blue", (self.r.run_dir / "journal.md").read_text())
        self.r.force_state(waiting="owner")  # the very same question again
        self.refused(self.clear())
        self.assertFalse(verification.spend(self.r.main, token))

    def test_a_token_expires_after_fifteen_minutes(self):
        self.wait()
        now = time.time_ns()
        for age, live in ((14, 1), (16, 0), (-1, 0)):
            with self.subTest(age), patch.object(time, "time_ns", lambda age=age: now - age * MINUTE):
                self.mint_here()
            self.assertEqual(len(verification.live_tokens(self.r.main, "ABC-1", "clear")), live)
            for token in verification.live_tokens(self.r.main, "ABC-1", "clear"):
                verification.spend(self.r.main, token)
        self.refused(self.clear())
        self.assertEqual(self.waiting(), "owner")

    def mint_here(self, ticket="ABC-1", verb="clear"):
        return verification.add_token(self.r.main, ticket, verb, {"words": "x"}, "owner")

    def test_a_token_is_for_one_verb_one_ticket_and_what_it_says(self):
        self.wait()
        self.mint_here(ticket="ABC-2")
        self.mint_here(verb="another-round")
        self.refused(self.clear())
        self.mint("clear", "blue")
        self.refused(self.clear("red"), "the token says words 'blue', not words 'red'")
        self.assertEqual(self.clear("blue")[0], 0)  # the refusal did not use it up

    def test_a_token_does_not_answer_a_later_question(self):
        self.wait()
        self.mint()
        self.wait("may I drop the table?")
        self.refused(self.clear(), "what the owner answered has changed")
        self.assertEqual(self.waiting(), "owner")

    def test_a_forged_or_edited_token_is_nothing(self):
        self.wait()
        self.mint("clear", "blue")
        [path] = (Path(self.r.env["HARNESS_HOME"]) / "verifications").glob("*/_tokens/ABC-1/*.json")
        path.write_text(path.read_text().replace("blue", "green"))
        self.refused(self.clear())

    def test_owner_token_refuses_inside_the_run(self):
        self.wait()
        for name in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID"):
            self.r.env.pop(name, None)
        # The run's own process, with nothing in its environment, and any agent session.
        self.refused(self.r.h("owner-token", "ABC-1", "clear"), "the run cannot answer for the owner")
        (self.r.run_dir / ".lock").unlink()
        self.r.env["CLAUDECODE"] = "1"
        self.refused(self.r.h("owner-token", "ABC-1", "clear"), "an agent session started this")
        self.assertEqual(verification.live_tokens(self.r.main, "ABC-1", "clear"), [])

    def test_a_refused_verb_keeps_the_token(self):
        r = self.r
        r.force_state(kind="investigate")
        (r.run_dir / "diagnosis.md").write_text("Verdict: fix\n")
        self.mint("go", "yes")
        self.refused(r.h("owner", "ABC-1", "go"), "diagnosis gate")
        self.assertEqual(len(verification.live_tokens(r.main, "ABC-1", "go")), 1)
        # What the owner said go to is not what is there now.
        (r.run_dir / "diagnosis.md").write_text("Verdict: fix\nBase: hotfix\n")
        self.refused(r.h("owner", "ABC-1", "go"), "has changed since the token was minted")
        self.refused(r.h("owner", "ABC-1", "go", "--base", "hotfix"), "the token says base 'main'")
        # A stop takes the unused go back.
        self.mint("stop", "leave it")
        self.assertEqual(verification.live_tokens(r.main, "ABC-1", "go"), [])

    def test_a_wait_on_the_hub_needs_no_token(self):
        self.assertEqual(self.r.h("wait", "ABC-1", "clarify", "Q1")[0], 3)
        self.assertEqual(self.clear()[0], 0)
        self.assertEqual(self.r.token("clear")[0], 2)

    def test_feedback_that_opens_no_gate_needs_no_token(self):
        self.assertEqual(self.r.h("owner", "ABC-1", "change-request", "also show the unit")[0], 0)
        self.assertEqual(self.r.h("owner", "ABC-1", "correction")[0], 2)


class WaitingRun(unittest.TestCase):
    """The ticket id and the repo path come from outside, and lead to a run folder or nowhere."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)

    def found(self, key, path):
        return owner_token.waiting_run(key, {"repo": "ios"}, {"ios": {"path": str(path)}})[0]

    def test_a_ticket_id_does_not_leave_the_run_folder(self):
        self.assertIsNotNone(self.found("ABC-1", self.r.main))
        outside = self.r.main / "outside"
        outside.mkdir()
        (outside / "state.yaml").write_text((self.r.run_dir / "state.yaml").read_text())
        for key in ("../outside", str(outside), "../task/ABC-1", "ABC-1/", "."):
            with self.subTest(key):
                self.assertIsNone(self.found(key, self.r.main))

    def test_a_repo_path_is_absolute(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.r.main)
        for path in (".", "", f"../{self.r.main.name}"):
            with self.subTest(path):
                self.assertIsNone(self.found("ABC-1", path))


class AnswerAtOnce(unittest.TestCase):
    """`owner_token.answer`, which Tower and `autopilot answer` share: what happens between its check and its verb."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        env = patch.dict(os.environ, {k: self.r.env[k] for k in ("HARNESS_HOME", "PATH")})
        env.start()
        self.addCleanup(env.stop)
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        self.r.h("wait", "ABC-1", "owner", "pick a colour")
        self.run_ = core.Run("ABC-1", self.r.main)

    def answer(self, meanwhile):
        def run(*args, **kwargs):
            meanwhile()
            return subprocess.run(*args, **kwargs)
        mark = owner_token.question(self.run_.state(), "clear")
        try:
            return owner_token.answer(self.run_, "clear", mark, "tapped", "test", HARNESS, run)
        finally:
            self.assertEqual(verification.live_tokens(self.r.main, "ABC-1", "clear"), [])

    def test_a_wait_that_ended_in_between_is_not_reported_as_answered(self):
        with self.assertRaises(owner_token.Closed):
            self.answer(lambda: self.r.force_state(waiting="", waiting_reason="", waiting_since=""))

    def test_a_question_that_changed_in_between_stays_open(self):
        with self.assertRaises(owner_token.Closed):
            self.answer(lambda: self.r.h("wait", "ABC-1", "owner", "may I drop the table?"))
        self.assertEqual(self.run_.state().waiting_reason, "may I drop the table?")

    def test_a_verb_refuses_the_token_of_a_question_that_is_no_longer_open(self):
        for verb, asks, newer in (
                ("clear", {"waiting_reason": "pick a colour"}, {"waiting_reason": "may I drop the table?"}),
                ("another-round", {"waiting_reason": "Review round 3 ended", "review_cap_head": "abc", "review_cap_round": "3"},
                 {"waiting_reason": "Review round 4 ended", "review_cap_head": "def", "review_cap_round": "4"})):
            with self.subTest(verb):
                self.r.force_state(waiting="owner", **asks)
                owner_token.mint(self.run_, verb, {"words": "yes"}, "test")
                self.r.force_state(**newer)
                before = (self.r.run_dir / "state.yaml").read_text()
                code, out = self.r.h(*(("wait", "ABC-1", "clear") if verb == "clear" else ("owner", "ABC-1", verb)))
                self.assertEqual(code, 1, out)
                self.assertIn("what the owner answered has changed", out)
                self.assertEqual((self.r.run_dir / "state.yaml").read_text(), before)

    def test_a_round_allowed_while_the_run_asks_something_else_leaves_that_question_open(self):
        self.r.force_state(waiting_reason="Review round 3 ended", review_cap_head="abc", review_cap_round="3")
        mark, mint = owner_token.question(self.run_.state(), "another-round"), owner_token.mint

        def slow(*args):
            self.r.h("wait", "ABC-1", "owner", "may I drop the table?")
            return mint(*args)

        with patch.object(owner_token, "mint", slow):
            owner_token.answer(self.run_, "another-round", mark, "tapped", "test", HARNESS)
        state = self.run_.state()
        self.assertEqual((state.waiting, state.waiting_reason, bool(state.review_extra)),
                         ("owner", "may I drop the table?", True))

    def test_a_wait_that_ends_while_the_token_is_made_is_closed(self):
        mark, mint = owner_token.question(self.run_.state(), "clear"), owner_token.mint

        def slow(*args):
            self.r.force_state(waiting="", waiting_reason="", waiting_since="")
            return mint(*args)

        with patch.object(owner_token, "mint", slow), self.assertRaises(owner_token.Closed):
            owner_token.answer(self.run_, "clear", mark, "tapped", "test", HARNESS)

    def test_a_command_that_cannot_start_leaves_no_token(self):
        def fails():
            raise OSError("no such program")
        with self.assertRaises(OSError):
            self.answer(fails)
        self.assertEqual(self.run_.state().waiting, "owner")


class Waivers(unittest.TestCase):
    def open(self, contract=contract_of(2)):
        self.r = Repo(contract=contract)
        self.addCleanup(self.r.close)
        self.assertEqual(self.r.h("init", "abc-1")[0], 0)
        (self.r.run_dir / "intent.md").write_text(AUTH_INTENT)
        self.assertEqual(self.r.h("prove", "ABC-1", "A2", "--method", "device", "--result", "not-verified",
                                  "--note", "no phone")[0], 0)

    def a2(self):
        code, out = self.r.h("verify-index", "ABC-1")
        return next(line for line in out.splitlines() if line.startswith("| A2 ")), out

    def test_a_waiver_the_run_wrote_into_a_contract_is_not_one(self):
        self.open()
        forged = contract_of(2, '- A2: "no phone this week"')
        (self.r.main / "tickets" / "ABC-1.md").write_text(forged)
        (self.r.run_dir / "contract.md").write_text(forged)
        for contract in (self.r.main / "tickets" / "ABC-1.md", self.r.run_dir / "contract.md"):
            self.r.force_state(contract=str(contract))
            line, out = self.a2()
            self.assertNotIn("WAIVED", line)
            self.assertIn("A2: a risk item not verified needs an owner waiver", out)
            self.assertIn('harness owner-token ABC-1 waive A2 "<their words>"', out)
            self.assertIn("which counts only from a contract on the base", out)

    def test_an_owner_token_records_a_waiver_for_the_item_as_it_reads(self):
        self.open()
        self.assertEqual(self.r.token("waive", "A1", "x")[0], 2)  # not a risk item
        self.assertEqual(self.r.token("waive", "A9", "x")[0], 2)
        code, out = self.r.owner("waive", "A2", "no phone this week")
        self.assertEqual(code, 0, out)
        self.assertIn("WAIVED", self.a2()[0])
        intent = self.r.run_dir / "intent.md"
        intent.write_text(intent.read_text().replace("Sign-in works on a phone", "Money moves"))
        self.assertNotIn("WAIVED", self.a2()[0])

    def test_a_waiver_in_the_approved_contract_counts(self):
        self.open()
        env = {k: self.r.env[k] for k in ("HARNESS_HOME", "PATH")}
        with patch.dict(os.environ, env):
            verification.approve_contract(self.r.main, "ABC-1", contract_of(2, '- A2: "no phone this week"'), "owner")
        self.assertIn("WAIVED", self.a2()[0])


if __name__ == "__main__":
    unittest.main()
