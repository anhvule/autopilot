"""Live trial 1 fixes 05: in a run Autopilot started, a blocking question waits on the owner, and only they close it."""
import json
import sys
import unittest
from pathlib import Path

from support import PLUGIN, Repo
from test_hotfix import HOTFIX, TEMPLATE, Release

sys.path.insert(0, str(PLUGIN / "skills" / "build" / "scripts"))
import owner_token  # noqa: E402

ASK = ("clarify", "ABC-1", "ask", "--blocking", "--context", "which unit?", "--options", "A cents / B dollars")
AS_OWNER = ("--by", "owner", "--source", "session")


class Asked:
    """Helpers on `self.r`, a Repo with a run of ABC-1."""

    def autopilot(self, status="running", ticket="ABC-1", path=None):
        """Autopilot's Ledger has the ticket, as this status."""
        home = Path(self.r.env["HARNESS_HOME"]) / "autopilot"
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.toml").write_text(f'[repos.ios]\npath = "{path or self.r.main}"\n')
        (home / "ledger.json").write_text(json.dumps({"tickets": {ticket: {"repo": "ios", "status": status}}}))

    def state(self, key="waiting"):
        return self.r.h("state", "ABC-1", "--get", key)[1].strip()

    def waits(self):
        return self.state(), self.state("waiting_reason")

    def file(self):
        return (self.r.run_dir / "clarify.md").read_text()

    def ask(self, *args, code=3):
        got, out = self.r.h(*(args or ASK))
        self.assertEqual(got, code, out)
        return out

    def shown(self):
        """What `status --json` has on the question, once a pass has seen the wait."""
        rec = {"repo": "ios", "status": "blocked", "detail": f"ABC-1 needs you: {self.waits()[1]}"}
        return owner_token.blocking_question("ABC-1", rec, {"ios": {"path": str(self.r.main)}})


class Question(Asked, unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)

    def test_it_waits_on_the_owner_with_its_text(self):
        self.autopilot()
        out = self.ask()
        self.assertIn("WAITING-OWNER ABC-1 Q1: which unit?", out)
        self.assertIn('harness owner-token ABC-1 answer Q1 "<their words>"', out)
        self.assertEqual(self.waits(), ("owner", "Q1: which unit?"))

    def test_an_unattended_run_does_too(self):
        self.autopilot()
        self.r.force_state(unattended="true")
        self.ask()
        self.assertEqual(self.waits(), ("owner", "Q1: which unit?"))

    def test_one_with_a_hub_does_too_and_a_hubs_answer_leaves_the_owner_a_tap(self):
        self.autopilot()
        hub = self.r.main.parent / "hub"
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text() + f'\n[hub]\ntasks_dir = "{hub}"\n')
        self.r.force_state(unattended="true", hub_slug="pay")
        self.ask()
        self.assertEqual((self.waits(), self.shown()["id"]), (("owner", "Q1: which unit?"), "Q1"))
        path = hub / "pay" / "clarify" / "ABC-1.md"
        path.write_text(path.read_text().replace("status: OPEN", "status: ANSWERED"))
        self.assertEqual(self.shown(), {})
        self.assertEqual(self.r.owner("clear")[0], 0)
        self.assertEqual(self.waits(), ("", ""))

    def test_a_question_that_does_not_block_waits_for_nobody(self):
        self.autopilot()
        self.ask("clarify", "ABC-1", "ask", "--context", "round?", "--options", "o", "--assumed", "up", code=0)
        self.assertEqual(self.waits(), ("", ""))

    def test_the_run_cannot_close_it_whoever_it_names(self):
        self.autopilot()
        self.ask()
        before = self.file()
        for who in ("owner", "Owner", "run", "hub"):
            with self.subTest(who):
                code, out = self.r.h("clarify", "ABC-1", "answer", "Q1", "A cents", "--by", who, "--source", "session")
                self.assertEqual(code, 1, out)
                self.assertIn("Owner token", out)
                self.assertIn('harness owner-token ABC-1 answer', out)
        self.assertEqual((self.file(), self.waits()), (before, ("owner", "Q1: which unit?")))

    def test_nor_answer_any_other_question_as_the_owner(self):
        self.autopilot()
        self.ask("clarify", "ABC-1", "ask", "--context", "round?", "--options", "o", "--assumed", "up", code=0)
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q1", "down", *AS_OWNER)[0], 1)
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q1", "down", "--by", "run", "--source", "session")[0], 0)

    def test_the_owners_token_closes_it_with_their_words(self):
        self.autopilot()
        self.ask()
        code, out = self.r.token("answer", "Q1", "dollars, always")
        self.assertEqual(code, 0, out)
        self.assertIn("which unit?", out)
        code, out = self.r.h("clarify", "ABC-1", "answer", "Q1", "cents", *AS_OWNER)
        self.assertEqual(code, 1, out)  # not what the token says
        code, out = self.r.h("clarify", "ABC-1", "answer", "Q1")
        self.assertEqual(code, 0, out)
        for line in ("status: ANSWERED", "answer: dollars, always", "answered_by: owner", "source: owner-token"):
            self.assertIn(line, self.file())
        self.assertEqual(self.waits(), ("", ""))
        self.assertEqual(self.r.h("clarify", "ABC-1", "status")[0], 0)

    def test_a_token_is_for_the_question_it_was_made_for(self):
        self.autopilot()
        self.ask()
        self.ask()
        self.assertEqual(self.r.token("answer", "Q9", "x")[0], 2)
        self.assertEqual(self.r.token("answer", "Q1", "A cents")[0], 0)
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q2")[0], 1)
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q1")[0], 0)

    def test_a_second_question_waits_its_turn(self):
        self.autopilot()
        self.ask()
        self.ask("clarify", "ABC-1", "ask", "--blocking", "--context", "which bank?", "--options", "A / B")
        self.assertEqual(self.waits(), ("owner", "Q1: which unit?"))
        self.r.token("answer", "Q1", "A cents")
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q1")[0], 0)
        self.assertEqual(self.waits(), ("owner", "Q2: which bank?"))

    def test_another_wait_is_not_overwritten_and_the_question_follows_it(self):
        self.autopilot()
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "run cap: hours")[0], 3)
        self.ask()
        self.assertEqual(self.waits(), ("owner", "run cap: hours"))
        self.assertEqual(self.r.owner("clear")[0], 0)
        self.assertEqual(self.waits(), ("owner", "Q1: which unit?"))

    def test_an_open_retry_cap_is_the_wait_again_after_the_answer(self):
        self.autopilot()
        self.r.force_state(waiting_cap="TEST_FAIL")
        self.ask()
        self.r.token("answer", "Q1", "A cents")
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q1")[0], 0)
        self.assertEqual(self.waits(), ("owner", "Retry cap: TEST_FAIL"))

    def test_a_clear_does_not_answer_it(self):
        self.autopilot()
        self.ask()
        code, out = self.r.token("clear", "go on")
        self.assertEqual(code, 2, out)
        self.assertIn("harness owner-token ABC-1 answer Q1", out)
        self.assertEqual(self.r.h("wait", "ABC-1", "clear")[0], 1)
        self.assertEqual(self.waits(), ("owner", "Q1: which unit?"))

    def test_status_shows_its_text_and_choices(self):
        self.autopilot()
        self.ask()
        found = self.shown()
        self.assertRegex(found.pop("mark"), r"\A[0-9a-f]{12}\Z")
        self.assertEqual(found, {"id": "Q1", "text": "which unit?", "choices": [{"text": "A cents"}, {"text": "B dollars"}]})

    def test_one_option_is_a_description_and_no_choice(self):
        self.autopilot()
        self.ask("clarify", "ABC-1", "ask", "--blocking", "--context", "which tag?", "--options", "a tag, such as release/1.4")
        self.assertNotIn("choices", self.shown())

    def earlier(self, rel, text):
        path = self.r.main / "task" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_an_earlier_answer_of_theirs_is_the_first_choice_with_where_it_was_said(self):
        self.autopilot()
        self.earlier("adhoc-pay/inputs.md", "# adhoc-pay inputs\n\nWe always count in dollars here.\n")
        self.ask(*ASK, "--earlier", "dollars", "--said", "task/adhoc-pay/inputs.md:3")
        self.assertEqual(self.shown()["choices"], [
            {"text": "dollars", "owner_said": 'task/adhoc-pay/inputs.md:3: "We always count in dollars here."'},
            {"text": "A cents"}, {"text": "B dollars"}])

    def test_an_option_they_chose_before_is_shown_once(self):
        self.autopilot()
        self.earlier("ABC-0/clarify.md", "\n## Q2\nstatus: ANSWERED\nblocking: true\nasked: x\ncontext: which unit?\n"
                                         "options: A / B\nanswer: B dollars\nsource: session\nanswered_by: owner\n")
        self.ask(*ASK, "--earlier", "B dollars", "--said", "task/ABC-0/clarify.md Q2")
        self.assertEqual([c["text"] for c in self.shown()["choices"]], ["B dollars", "A cents"])

    def test_an_earlier_answer_the_owner_did_not_give_there_is_refused(self):
        self.autopilot()
        self.earlier("adhoc-pay/inputs.md", "# adhoc-pay inputs\n\ndollars\nEvidence handed over at the start:\npounds\n")
        self.earlier("ABC-0/clarify.md", "\n## Q1\nstatus: ANSWERED\nblocking: true\ncontext: which unit?\noptions: A / B\n"
                                         "answer: yen\nsource: session\nanswered_by: run\n")
        for words, where in (("cents", "task/adhoc-pay/inputs.md:3"), ("pounds", "task/adhoc-pay/inputs.md:5"),
                             ("dollars", "task/adhoc-pay/inputs.md:9"), ("demo", "README.md:1"), ("yen", "task/ABC-0/clarify.md Q1")):
            with self.subTest(where=where, words=words):
                self.ask(*ASK, "--earlier", words, "--said", where, code=1)
        self.ask(*ASK, "--earlier", "dollars", code=2)
        self.assertFalse((self.r.run_dir / "clarify.md").exists())

    def test_what_an_autopilot_run_closed_as_the_owner_is_no_answer_of_theirs(self):
        """Live trial 1: KAN-7 closed its own question so, with an older version."""
        self.autopilot("delivered", ticket="KAN-7")
        self.earlier("KAN-7/clarify.md", "\n## Q1\nstatus: ANSWERED\nblocking: true\ncontext: which unit?\noptions: A / B\n"
                                         "answer: dollars\nsource: session\nanswered_by: owner\n")
        self.ask(*ASK, "--earlier", "dollars", "--said", "task/KAN-7/clarify.md Q1", code=1)

    def test_a_clarify_file_that_cannot_be_read_shows_nothing_and_breaks_nothing(self):
        self.autopilot()
        self.ask()
        (self.r.run_dir / "clarify.md").write_bytes(b"\xff\xfe## Q1\n")
        rec = {"repo": "ios", "status": "blocked", "detail": "ABC-1 needs you: Q1: which unit?"}
        for shown in (owner_token.blocking_question, owner_token.open_question):
            self.assertEqual(shown("ABC-1", rec, {"ios": {"path": str(self.r.main)}}), {})

    def test_a_damaged_file_of_another_run_does_not_stop_an_earlier_answer(self):
        self.autopilot()
        for name, text in (("inputs.md", b"# Inputs\n\ndollars, always\n"), ("clarify.md", b"\xff\xfe## Q1\n")):
            path = self.r.main / "task" / "adhoc-pay" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text)
        self.ask(*ASK, "--earlier", "dollars", "--said", "task/adhoc-pay/inputs.md:3")

    def test_a_ledger_that_cannot_be_read_counts_as_autopilots(self):
        self.autopilot()
        (Path(self.r.env["HARNESS_HOME"]) / "autopilot" / "ledger.json").write_text("{")
        self.ask()
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q1", "A cents", *AS_OWNER)[0], 1)

    def test_done_refuses_while_it_is_open(self):
        self.autopilot()
        self.ask()
        self.assertIn("waiting on the owner: Q1: which unit?", self.r.h("done", "ABC-1")[1])


class Attended(Asked, unittest.TestCase):
    """A run Autopilot does not drive answers as it always did."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)

    def answers_itself(self):
        self.assertIn("ASKED Q1", self.ask(code=0))
        self.assertEqual(self.waits(), ("", ""))
        code, out = self.r.h("clarify", "ABC-1", "answer", "Q1", "B dollars", *AS_OWNER)
        self.assertEqual(code, 0, out)
        self.assertIn("source: session", self.file())

    def test_with_no_autopilot_at_all(self):
        self.answers_itself()

    def test_a_ticket_the_owner_adopted_or_that_autopilot_gave_up(self):
        for status in ("adopted", "lost", "failed", "cleaned"):
            with self.subTest(status):
                (self.r.run_dir / "clarify.md").unlink(missing_ok=True)
                self.autopilot(status)
                self.answers_itself()

    def test_another_ticket_or_the_same_id_in_another_repo(self):
        for how in ({"ticket": "ABC-2"}, {"path": self.r.main.parent}):
            with self.subTest(how):
                (self.r.run_dir / "clarify.md").unlink(missing_ok=True)
                self.autopilot(**how)
                self.answers_itself()

    def test_a_question_asked_before_the_owner_adopted_it(self):
        self.autopilot()
        self.ask()
        self.autopilot("adopted")
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q1", "B dollars", *AS_OWNER)[0], 0)
        self.assertEqual(self.waits(), ("", ""))


class ReleaseBranch(Asked, Release):
    """Row 10: the question a go opens."""
    template = ""
    SAID = "The hotfix goes to the branch release/1.4, always."

    def said(self, text=SAID, run="adhoc-app-closes-itself"):
        path = self.r.main / "task" / run / "inputs.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {run} inputs (verbatim, append-only)\n\n{text}\n")

    def asked(self):
        self.to_gate(HOTFIX)
        self.autopilot()
        code, out = self.go()
        self.assertEqual(code, 3, out)
        self.assertEqual((out.count("Which release branch"), out.count("STILL OPEN")), (1, 0), out)  # said once
        self.assertEqual(self.state(), "owner")
        self.assertTrue(self.state("waiting_reason").startswith("Q1: Which release branch"))
        return self.shown()

    def test_it_waits_on_the_owner_and_their_answer_is_used(self):
        self.release_branch()
        self.assertNotIn("choices", self.asked())
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q1", "release/1.4", *AS_OWNER)[0], 1)
        self.r.token("answer", "Q1", "release/1.4")
        self.assertEqual(self.r.h("clarify", "ABC-1", "answer", "Q1")[0], 0)
        code, out = self.r.h("init", "ABC-1", "--release-branch", "release/1.4")
        self.assertEqual((code, self.state("base"), self.waits()), (0, "release/1.4", ("", "")), out)

    def test_what_they_said_in_another_run_is_the_first_choice(self):
        self.release_branch()
        self.said()
        self.assertEqual(self.asked()["choices"], [{
            "text": "release/1.4", "owner_said": f'task/adhoc-app-closes-itself/inputs.md:3: "{self.SAID}"'}])

    def test_a_cleaned_run_counts_too(self):
        self.release_branch()
        self.said(run="_archive/adhoc-app-closes-itself")
        self.assertIn("_archive/", self.asked()["choices"][0]["owner_said"])

    def test_a_branch_that_does_not_fit_is_not_offered(self):
        self.r.sh("git", "checkout", "-q", "--orphan", "other")
        self.r.sh("git", "commit", "-q", "-m", "unrelated")
        self.release_branch(at="other")  # without the deployed commit
        self.r.sh("git", "checkout", "-q", "main")
        self.said("The hotfix goes to the branch release/1.4 or release/1.5, never to main.")
        self.assertNotIn("choices", self.asked())

    def test_with_a_template_that_names_the_branch_nothing_is_asked(self):
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text() + TEMPLATE)
        self.release_branch()
        self.to_gate(HOTFIX)
        self.autopilot()
        code, out = self.go()
        self.assertEqual((code, self.questions(), self.waits()), (0, "", ("", "")), out)


if __name__ == "__main__":
    unittest.main()
