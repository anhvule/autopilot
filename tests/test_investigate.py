"""Incident investigation 02: an investigate run reaches the gate with a Diagnosis (ADR 0006)."""
import json
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

from support import PLUGIN, Repo, remembered

sys.path.insert(0, str(PLUGIN / "autopilot"))
import autopilot  # noqa: E402

BUG = "def greet():\n    return 'HI'\n"

DIAGNOSIS = """\
# ABC-1 diagnosis

Verdict: fix
Deployed: {sha}

## Cause
- greet() returns upper case (greet.py:2)

## Evidence
- The screenshot note shows HI (evidence/report.txt)
- The owner saw it after the last release (`inputs.md`)

## Reproduction
`python3 -c "import greet; assert greet.greet() == 'hi'"` fails on the deployed build.
"""

CONTRACT = """\
# ABC-1 — Greeting is shouted
Repo: demo · Size: S

## Goal
Users see a lower-case greeting.

## Acceptance
1. greet() returns "hi"
2. README mentions greet

## Open
none

## Repo reality
| Assumes | Where |
| --- | --- |
| Greeting | greet.py:2 |
"""

INTENT = """\
# ABC-1 intent

Risk areas: none

## Acceptance
- A1 [unit] greet() returns "hi"
- A2 [static] README mentions greet
"""

PR_BODY = """\
## What
Greets in lower case.

## Proof
- A1 unit — test passes
- A2 static — README line

## Notes
None.
"""

FIXED = "def greet():\n    return 'hi'\n"
TEST_GREET = """\
import unittest

import greet


class Greet(unittest.TestCase):
    def test_lower(self):
        self.assertEqual(greet.greet(), "hi")

    def test_is_text(self):
        self.assertIsInstance(greet.greet(), str)
"""
REPRO = "python3 -m unittest test_greet"
DISCLOSED = "- The Reproduction is not-verified: no failing run was seen.\n"

HANDOFF = """\
# ABC-1 handoff

## Needs you
Nothing needs you from this run. It is claimed done, not yet verified.

## Decided for you
- Kept the greeting lowercase.
"""


class Investigation(unittest.TestCase):
    """A repo whose main has the bug, and an investigate run on it."""

    def setUp(self):
        self.r = Repo(files={"greet.py": BUG})
        self.addCleanup(self.r.close)
        self.sha = self.r.sh("git", "rev-parse", "HEAD")
        self.r.sh("git", "tag", "deployed")

    @remembered
    def start(self, *extra):
        code, out = self.r.h("init", "ABC-1", "--investigate", *(extra or ("--deployed", "deployed")))
        self.assertEqual(code, 0, out)
        (self.r.run_dir / "evidence" / "report.txt").write_text("the screen says HI\n")
        return out

    def diagnose(self, text=None, contract=CONTRACT):
        (self.r.run_dir / "diagnosis.md").write_text((text or DIAGNOSIS).replace("{sha}", self.sha))
        if contract is None:
            (self.r.run_dir / "contract.md").unlink(missing_ok=True)
        else:
            (self.r.run_dir / "contract.md").write_text(contract)

    def check(self):
        return self.r.h("diagnosis", "ABC-1", "check")

    def cold_read(self, findings=(), n=1):
        path = self.r.review("diagnosis", self.sha, findings, n=n)
        code, out = self.r.h("review", "ABC-1", "record", "--file", path)
        self.assertEqual(code, 0, out)

    def owner(self, kind, words="yes, go"):
        return self.r.owner(kind, words)

    @remembered
    def to_gate(self):
        self.start()
        self.diagnose()
        self.cold_read()
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)

    def state(self, key):
        return self.r.h("state", "ABC-1", "--get", key)[1].strip()


class Start(Investigation):
    def test_init_records_an_investigate_run_in_the_full_lane(self):
        out = self.start()
        self.assertIn("NEW ABC-1", out)
        self.assertEqual(self.state("kind"), "investigate")
        self.assertEqual(self.state("lane"), "full")
        # The repo has tickets/ABC-1.md, but the Diagnosis writes this run's contract.
        self.assertEqual(self.state("contract"), "")
        self.assertTrue((self.r.run_dir / "inputs.md").exists())

    def test_a_ticket_without_a_contract_file_can_be_investigated(self):
        code, out = self.r.h("init", "ABC-9", "--investigate")
        self.assertEqual(code, 0, out)

    def test_adhoc_slug_starts_an_investigate_run(self):
        code, out = self.r.h("init", "--investigate", "--adhoc", "shouted-greeting")
        self.assertEqual(code, 0, out)
        self.assertIn("NEW adhoc-shouted-greeting", out)

    def test_refused_arguments(self):
        for args, words in (
                (("ABC-1", "--investigate", "--unattended"), "--unattended"),
                (("--investigate",), "ticket id"),
                (("ABC-1", "--investigate", "--contract", "tickets/ABC-1.md"), "--contract")):
            with self.subTest(args=args):
                code, out = self.r.h("init", *args)
                self.assertEqual(code, 2, out)
                self.assertIn(words, out)
        self.assertFalse(self.r.run_dir.exists())

    def test_resume_keeps_the_kind_and_stays_attended(self):
        self.start()
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("investigate", out)
        self.assertEqual(self.r.h("init", "ABC-1", "--unattended")[0], 2)

    def test_an_ordinary_run_cannot_be_turned_into_an_investigation(self):
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        code, out = self.r.h("init", "ABC-1", "--investigate")
        self.assertEqual(code, 2, out)
        # A run folder with no `kind` loads as an ordinary run.
        self.assertEqual(self.state("kind"), "")
        self.assertIn("LANE quick", self.r.h("lane", "ABC-1")[1])
        (self.r.run_dir / "intent.md").write_text(INTENT)
        self.assertEqual(self.r.h("intent", "ABC-1")[0], 0)
        self.assertNotIn("diagnosis", self.r.h("done", "ABC-1")[1])
        self.assertEqual(self.owner("go")[0], 2)
        self.assertEqual(self.check()[0], 2)

    def test_lane_is_full_whatever_the_touches(self):
        self.start()
        code, out = self.r.h("lane", "ABC-1", "--modules", "1", "--open-questions", "0")
        self.assertEqual(code, 0, out)
        self.assertIn("LANE full", out)
        self.assertEqual(self.state("lane"), "full")


class DiagnosisCheck(Investigation):
    def setUp(self):
        super().setUp()
        self.start()

    def assert_refused(self, text, words, contract=CONTRACT):
        self.diagnose(text, contract)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn(words, out)

    def test_a_complete_diagnosis_passes(self):
        self.diagnose()
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("Verdict fix", out)

    def test_exactly_one_known_verdict(self):
        for text, words in (
                (DIAGNOSIS.replace("Verdict: fix\n", ""), "no Verdict"),
                (DIAGNOSIS.replace("Verdict: fix\n", "Verdict: fix\n**Verdict:** elsewhere\n"), "2 Verdict lines"),
                (DIAGNOSIS.replace("Verdict: fix", "Verdict: wontfix"), "unknown Verdict"),
                (DIAGNOSIS.replace("Verdict: fix", "Verdict: fix | not-code"), "unknown Verdict")):
            with self.subTest(words=words, text=text[:60]):
                self.assert_refused(text, words)

    def test_every_claim_needs_a_citation(self):
        cause = "- greet() returns upper case (greet.py:2)"
        for new, words in (
                ("- greet() returns upper case", "no citation"),
                (cause + "\n- it started on Monday", "it started on Monday"),
                (cause + "\n\nThe release was rushed.", "The release was rushed"),
                ("- greet() returns upper case (greet.py)", "no citation"),
                (cause + "\n\n#42 is when it broke", "#42 is when it broke"),
                ("- greet() returns upper case (evidence/../diagnosis.md)", "evidence/../diagnosis.md"),
                ("- greet() returns upper case (greet.py:40)", "greet.py:40"),
                ("- greet() returns upper case (evidence/missing.txt)", "evidence/missing.txt"),
                ("- greet() returns upper case (evidence/report.txt:9)", "evidence/report.txt:9"),
                ("| what | where |\n| --- | --- |\n| upper case | greet.py:2 |\n| rushed | |", "rushed")):
            with self.subTest(new=new):
                self.assert_refused(DIAGNOSIS.replace(cause, new), words)

    def test_a_quoted_log_block_is_not_a_claim(self):
        self.diagnose(DIAGNOSIS.replace("## Reproduction", "```\nERROR HI\n```\n\n## Reproduction"))
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_cause_evidence_and_reproduction_are_required(self):
        for section, words in (("Cause", "## Cause"), ("Evidence", "## Evidence"),
                               ("Reproduction", "## Reproduction")):
            with self.subTest(section=section):
                self.assert_refused(DIAGNOSIS.replace(f"## {section}", "## Other"), words)

    def test_a_deployed_sha_is_required_unless_not_code(self):
        bare = DIAGNOSIS.replace("Deployed: {sha}\n", "")
        self.assert_refused(bare, "Deployed")
        self.assert_refused(DIAGNOSIS.replace("{sha}", "last tuesday"), "Deployed")
        self.diagnose(bare.replace("Verdict: fix", "Verdict: not-code"), contract=None)
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_a_fix_needs_a_usable_contract(self):
        self.assert_refused(None, "contract.md", contract=None)
        self.assert_refused(None, "acceptance", contract=CONTRACT.replace("2. README mentions greet\n", ""))
        self.assert_refused(None, "Repo reality", contract=CONTRACT.split("## Repo reality")[0])
        self.assert_refused(None, "greet.py:99", contract=CONTRACT.replace("greet.py:2", "greet.py:99"))


class Gate(Investigation):
    def test_go_needs_a_cold_read_of_this_diagnosis(self):
        self.start()
        self.diagnose()
        code, out = self.owner("go")
        self.assertEqual(code, 1, out)
        self.assertIn("plan-reviewer", out)
        # A review of an intent is not a review of the Diagnosis.
        path = self.r.review("plan", self.sha)
        self.assertEqual(self.r.h("review", "ABC-1", "record", "--file", path)[0], 0)
        self.assertEqual(self.owner("go")[0], 1)
        self.cold_read(n=2)
        self.diagnose(DIAGNOSIS.replace("upper case", "capitals"))
        code, out = self.owner("go")
        self.assertEqual(code, 1, out)
        self.assertIn("changed", out)
        self.cold_read(n=3)
        code, out = self.owner("go")
        self.assertEqual(code, 0, out)

    def test_go_needs_a_diagnosis_that_passes_the_check(self):
        self.start()
        self.diagnose(DIAGNOSIS.replace("Verdict: fix\n", ""))
        self.cold_read()
        code, out = self.owner("go")
        self.assertEqual(code, 1, out)
        self.assertIn("no Verdict", out)
        self.assertEqual(self.state("gate"), "")

    def test_open_findings_on_the_diagnosis_hold_the_gate(self):
        self.start()
        self.diagnose()
        self.cold_read([{"severity": "P1", "file": "greet.py", "line": 2, "summary": "wrong cause"}])
        code, out = self.owner("go")
        self.assertEqual(code, 1, out)
        self.assertIn("R1-F1", out)
        self.r.h("review", "ABC-1", "resolve", "R1-F1", "--how", "rejected", "--reason", "wrong",
                 "--note", "cause is right")
        self.assertEqual(self.owner("go")[0], 0)

    def test_nothing_is_built_before_go(self):
        self.to_gate()
        (self.r.run_dir / "intent.md").write_text(INTENT)
        (self.r.run_dir / "pr-body.md").write_text(PR_BODY)
        for args in (("intent", "ABC-1"),
                     ("pr", "ABC-1", "--title", "t", "--body-file", str(self.r.run_dir / "pr-body.md")),
                     ("done", "ABC-1")):
            with self.subTest(cmd=args[0]):
                code, out = self.r.h(*args)
                self.assertEqual(code, 1, out)
                self.assertIn("diagnosis gate", out)
        self.assertFalse(self.r.gh_state.exists())

    def test_go_makes_the_run_contract_and_ends_the_wait(self):
        self.to_gate()
        code, out = self.owner("go", "go ahead")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("contract"), str(self.r.run_dir / "contract.md"))
        self.assertEqual(self.state("verdict"), "fix")
        self.assertEqual(self.state("deployed_sha"), self.sha)
        self.assertEqual(self.state("waiting"), "")
        self.assertIn("go ahead", (self.r.run_dir / "journal.md").read_text())

    def test_a_redirect_is_owner_feedback(self):
        self.to_gate()
        code, out = self.owner("redirect", "look at the web app instead")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("gate"), "redirect")
        self.assertEqual(self.state("waiting"), "")
        events = (self.r.run_dir / "owner-events.jsonl").read_text()
        self.assertIn("look at the web app instead", events)
        card = json.loads((self.r.run_dir / "scorecard.json").read_text())
        self.assertEqual(card["owner"]["redirect"], 1)
        (self.r.run_dir / "intent.md").write_text(INTENT)
        self.assertEqual(self.r.h("intent", "ABC-1")[0], 1)

    def test_stop_ends_the_run(self):
        self.to_gate()
        code, out = self.owner("stop", "not worth it")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("status"), "stopped")
        self.assertTrue(json.loads(self.r.h("state", "ABC-1", "--json")[1])["done"])
        self.assertEqual(self.r.h("done", "ABC-1")[0], 1)

    def test_go_on_a_verdict_other_than_fix_builds_nothing(self):
        self.start()
        self.diagnose(DIAGNOSIS.replace("Verdict: fix", "Verdict: elsewhere"), contract=None)
        self.cold_read()
        self.assertEqual(self.owner("go", "seen")[0], 0)
        self.assertEqual(self.state("contract"), "")
        (self.r.run_dir / "intent.md").write_text(INTENT)
        code, out = self.r.h("intent", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("elsewhere", out)

    def test_a_delivered_run_has_no_gate_to_answer(self):
        self.to_gate()
        self.assertEqual(self.owner("go")[0], 0)
        self.r.force_state(status="delivered")
        code, out = self.owner("redirect", "actually")
        self.assertEqual(code, 2, out)
        self.assertEqual(self.state("gate"), "go")
        self.assertNotIn("actually", (self.r.run_dir / "owner-events.jsonl").read_text())

    def test_a_diagnosis_review_needs_a_diagnosis(self):
        self.start()
        code, out = self.r.h("review", "ABC-1", "record", "--file", self.r.review("diagnosis", self.sha))
        self.assertEqual(code, 2, out)


class AfterGo(Investigation):
    def test_the_run_goes_on_as_an_ordinary_full_lane_run(self):
        r = self.r
        self.to_gate()
        self.assertEqual(self.owner("go")[0], 0)
        (r.run_dir / "intent.md").write_text(INTENT)
        code, out = r.h("intent", "ABC-1")
        self.assertEqual(code, 0, out)
        r.write("greet.py", FIXED)
        r.write("test_greet.py", TEST_GREET)
        r.write("README.md", "demo\nSee greet.\n")
        head = r.commit("greet.py", "test_greet.py", "README.md")
        for n, kind in enumerate(("code", "fresh"), 2):
            self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review(kind, head, n=n))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        code, out = r.h("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--cmd", REPRO)
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        (r.run_dir / "pr-body.md").write_text(PR_BODY)
        code, out = r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 0, out)
        (r.run_dir / "handoff.md").write_text(HANDOFF)
        # The cold read of the Diagnosis does not stand in for the plan review of the intent.
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("full lane needs a plan review", out)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("plan", head, n=4))[0], 0)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS diagnosis gate", out)
        self.assertIn("PASS Reproduction", out)


def handoff(needs="Nothing needs you from this run. It is claimed done, not yet verified.", extra=""):
    return f"# ABC-1 handoff\n\n## Needs you\n{needs}\n\n## Decided for you\n- Changed nothing here.\n{extra}"


STEPS = "- [approval] Set GREETING_CASE=lower in the production config. Recommended: today."
ENDINGS = {
    "not-code": handoff(STEPS),
    "cannot-reproduce": handoff(extra="\n## Evidence so far\n- The report shows HI (evidence/report.txt)\n"),
    "elsewhere": handoff(extra="\nThe draft contract for the web repo is draft-contract.md.\n"),
}
DRAFT = CONTRACT.split("## Repo reality")[0].replace("Repo: demo", "Repo: web")


class NonFix(Investigation):
    def answered(self, verdict, kind=None, contract=None):
        kind = kind or ("stop" if verdict == "cannot-reproduce" else "go")
        self.start()
        self.diagnose(DIAGNOSIS.replace("Verdict: fix", f"Verdict: {verdict}"), contract=contract)
        self.cold_read()
        code, out = self.owner(kind, "seen")
        self.assertEqual(code, 0, out)

    def write(self, name, text):
        (self.r.run_dir / name).write_text(text)

    def finish(self, verdict):
        self.write("handoff.md", ENDINGS[verdict])
        if verdict == "elsewhere":
            self.write("draft-contract.md", DRAFT)

    def done(self):
        return self.r.h("done", "ABC-1")

    def assert_not_done(self, words):
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn(words, out)
        self.assertNotEqual(self.state("status"), "delivered")


class EndWithoutPR(NonFix):
    def test_each_non_fix_verdict_is_done_without_a_pr(self):
        for verdict in ENDINGS:
            with self.subTest(verdict=verdict):
                self.setUp()
                self.answered(verdict)
                self.finish(verdict)
                code, out = self.done()
                self.assertEqual(code, 0, out)
                self.assertIn(f"Verdict {verdict}", out)
                self.assertNotIn("draft PR", out)
                self.assertEqual(self.state("status"), "delivered")
                state = json.loads(self.r.h("state", "ABC-1", "--json")[1])
                self.assertEqual(state["verdict"], verdict)
                self.assertFalse(self.r.gh_state.exists())

    def test_done_needs_the_diagnosis_the_handoff_and_the_answer(self):
        self.start()
        self.diagnose(DIAGNOSIS.replace("Verdict: fix", "Verdict: not-code"), contract=None)
        self.cold_read()
        self.finish("not-code")
        self.assert_not_done("has not answered")
        self.assertEqual(self.owner("redirect", "look again")[0], 0)
        self.assert_not_done("has not answered")
        self.assertEqual(self.owner("go", "seen")[0], 0)
        (self.r.run_dir / "handoff.md").unlink()
        self.assert_not_done("handoff.md")
        self.finish("not-code")
        diagnosis = (self.r.run_dir / "diagnosis.md").read_text()
        self.write("diagnosis.md", diagnosis.replace("upper case", "capitals"))
        self.assert_not_done("changed after the owner answered")
        (self.r.run_dir / "diagnosis.md").unlink()
        self.assert_not_done("missing")

    def test_each_handoff_carries_what_its_verdict_owes(self):
        for verdict, words in (("not-code", "steps"), ("cannot-reproduce", "Evidence so far"),
                               ("elsewhere", "draft-contract.md")):
            with self.subTest(verdict=verdict):
                self.setUp()
                self.answered(verdict)
                self.write("handoff.md", handoff())
                self.assert_not_done(words)

    def test_an_old_not_code_handoff_owes_the_steps_too(self):
        self.answered("not-code")
        self.finish("not-code")
        self.assertEqual(self.done()[0], 0)
        self.write("handoff.md", handoff("Nothing needs you. Good to ship."))
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn("lists the owner's steps", out)

    def test_elsewhere_needs_a_draft_contract_naming_a_repo(self):
        self.answered("elsewhere")
        self.write("handoff.md", ENDINGS["elsewhere"])
        self.assert_not_done("draft-contract.md")
        self.write("draft-contract.md", DRAFT.replace("Repo: web · Size: S\n", ""))
        self.assert_not_done("Repo:")
        self.write("draft-contract.md", DRAFT.replace("2. README mentions greet\n", ""))
        self.assert_not_done("acceptance")

    def test_a_run_that_changed_this_repo_is_not_done(self):
        self.answered("elsewhere")
        self.finish("elsewhere")
        root = self.r.main / ".worktrees" / "ABC-1"
        (root / "greet.py").write_text("changed\n")
        self.assert_not_done("uncommitted")
        self.r.sh("git", "commit", "-qam", "partial fix", cwd=root)
        self.assert_not_done("no change in this repo")

    def test_a_finished_run_can_be_cleaned_up(self):
        self.answered("not-code")
        self.assertEqual(self.r.h("cleanup", "ABC-1")[0], 1)
        self.finish("not-code")
        self.assertEqual(self.done()[0], 0)
        code, out = self.r.h("cleanup", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertFalse((self.r.main / ".worktrees" / "ABC-1").exists())


    def test_a_stopped_run_owes_its_handoff_before_cleanup(self):
        self.answered("not-code", kind="stop")
        self.assertEqual(self.r.h("cleanup", "ABC-1")[0], 1)
        self.finish("not-code")
        self.assertEqual(self.done()[0], 0)
        self.assertEqual(self.r.h("cleanup", "ABC-1")[0], 0)

    def test_a_stopped_fix_run_can_be_cleaned_up(self):
        self.answered("fix", kind="stop", contract=CONTRACT)
        code, out = self.r.h("cleanup", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_an_owner_fix_after_done_hides_the_verdict(self):
        self.answered("not-code")
        self.finish("not-code")
        self.assertEqual(self.done()[0], 0)
        self.assertEqual(self.r.owner("fix", "still broken", "--layer", "plan")[0], 0)
        self.assertNotIn("verdict", json.loads(self.r.h("state", "ABC-1", "--json")[1]))


class CannotReproduceGo(NonFix):
    def test_go_needs_a_contract(self):
        self.start()
        self.diagnose(DIAGNOSIS.replace("Verdict: fix", "Verdict: cannot-reproduce"), contract=None)
        self.cold_read()
        code, out = self.owner("go")
        self.assertEqual(code, 1, out)
        self.assertIn("contract.md", out)

    def test_go_continues_the_run_and_the_handoff_discloses_it(self):
        self.answered("cannot-reproduce", kind="go", contract=CONTRACT)
        self.assertEqual(self.state("contract"), str(self.r.run_dir / "contract.md"))
        self.assertEqual(self.state("reproduction"), "not-verified")
        self.write("intent.md", INTENT)
        code, out = self.r.h("intent", "ABC-1")
        self.assertEqual(code, 0, out)
        self.write("handoff.md", HANDOFF)
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("Reproduction", out)
        self.write("handoff.md", HANDOFF + "- The Reproduction is not-verified: no failing run was seen.\n")
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 0, out)
        # It builds, so it still owes a PR.
        self.assertIn("draft PR", self.done()[1])


class HandedOver(Investigation):
    """`init --investigate --evidence <dir>`: evidence another program hands over (bug-reproduction 01)."""
    ISSUE = b"# From a tester\n\n## Steps\n1. Open it\r\n2. It shouts: \xff\n"
    CRASH = b'{"frames": ["greet.py:2"]}\n\x00\x01'

    def setUp(self):
        super().setUp()
        self.given = self.r.main.parent / "given"
        (self.given / "events").mkdir(parents=True)
        (self.given / "issue.md").write_bytes(self.ISSUE)
        (self.given / "events" / "crash.json").write_bytes(self.CRASH)

    def init(self, *more, given=None):
        return self.r.h("init", "ABC-1", "--investigate", "--evidence", str(given or self.given), *more)

    def test_the_evidence_is_in_the_run_verbatim(self):
        code, out = self.init("--deployed", "deployed")
        self.assertEqual(code, 0, out)
        evidence, inputs = self.r.run_dir / "evidence", (self.r.run_dir / "inputs.md").read_bytes()
        self.assertEqual((evidence / "issue.md").read_bytes(), self.ISSUE)
        self.assertEqual((evidence / "events" / "crash.json").read_bytes(), self.CRASH)
        self.assertIn(self.ISSUE, inputs)
        self.assertIn(b"evidence/events/crash.json", inputs)
        self.assertNotIn(self.CRASH, inputs)  # a log is named there, as when the owner pastes one
        self.diagnose(DIAGNOSIS.replace("evidence/report.txt", "evidence/events/crash.json:1"))
        self.assertEqual(self.check()[0], 0, self.check()[1])

    def test_a_resume_changes_nothing_and_needs_no_folder(self):
        self.assertEqual(self.init()[0], 0)
        with (self.r.run_dir / "inputs.md").open("a") as f:
            f.write("redirected\n")
        before = (self.r.run_dir / "inputs.md").read_bytes()
        (self.given / "issue.md").unlink()
        code, out = self.init()
        self.assertEqual(code, 0, out)
        code, out = self.init(given=self.given / "gone")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.r.run_dir / "inputs.md").read_bytes(), before)

    def test_what_is_no_evidence_is_refused_and_nothing_is_made(self):
        def link(folder): (folder / "notes.md").symlink_to(self.r.main / "README.md")
        def linked_folder(folder): (folder / "more").symlink_to(self.r.main)
        def secret(folder): (folder / ".env").write_text("KEY=1\n")
        for n, (spoil, words) in enumerate(((link, "notes.md"), (linked_folder, "more"), (secret, ".env"))):
            with self.subTest(spoil.__name__):
                folder = self.given.with_name(f"given{n}")
                folder.mkdir()
                (folder / "issue.md").write_text("it shouts\n")
                spoil(folder)
                code, out = self.init(given=folder)
                self.assertEqual(code, 2, out)
                self.assertIn(words, out)
        empty = self.given.with_name("empty")
        empty.mkdir()
        for folder in (empty, self.given.with_name("gone"), self.given / "issue.md"):
            with self.subTest(folder.name):
                self.assertEqual(self.init(given=folder)[0], 2)
        self.assertFalse(self.r.run_dir.exists())

    def test_it_belongs_to_an_attended_investigation(self):
        code, out = self.r.h("init", "ABC-1", "--evidence", str(self.given))
        self.assertEqual(code, 2, out)
        self.assertIn("--evidence", out)
        code, out = self.init("--unattended")
        self.assertEqual(code, 2, out)
        self.assertIn("--unattended", out)
        self.assertFalse(self.r.run_dir.exists())


class ResultFile(NonFix):
    """`result.json`, the one file of the run folder another program reads (bug-reproduction 01)."""
    KEYS = {"verdict", "reproduction", "control", "suspect", "tried", "evidence", "notes"}

    @property
    def path(self):
        return self.r.run_dir / "result.json"

    def result(self):
        found = json.loads(self.path.read_text())
        self.assertEqual(set(found), self.KEYS)
        return found

    def test_the_gate_writes_it_from_the_diagnosis(self):
        self.start()
        self.assertFalse(self.path.exists())
        self.diagnose(DIAGNOSIS + "\n## Tried\n- the plain steps\n- low memory\n\n## Notes\nOnly on old phones.\n")
        self.cold_read()
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "which colour?")[0], 3)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)
        self.assertEqual(self.result(), {
            "verdict": "fix", "reproduction": "not-verified", "control": "not-run",
            "suspect": "greet() returns upper case (greet.py:2)", "tried": ["the plain steps", "low memory"],
            "evidence": [str(self.r.run_dir / "evidence" / "report.txt")], "notes": "Only on old phones."})

    def test_a_named_culprit_is_in_the_suspect(self):
        self.start()
        self.diagnose(DIAGNOSIS.replace("Deployed:", "Culprit: #12\nDeployed:"))
        self.r.h("wait", "ABC-1", "owner", "diagnosis")
        self.assertEqual(self.result()["suspect"], "greet() returns upper case (greet.py:2)\nCulprit: #12")

    def test_an_ordinary_run_that_waits_for_that_has_none(self):
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)
        self.assertFalse(self.path.exists())

    def test_a_redirect_takes_it_away_and_the_next_gate_writes_it_again(self):
        self.to_gate()
        self.assertEqual(self.result()["verdict"], "fix")
        self.assertEqual(self.owner("redirect", "look at the web app")[0], 0)
        self.assertFalse(self.path.exists())
        self.diagnose(DIAGNOSIS.replace("Verdict: fix", "Verdict: elsewhere"), contract=None)
        self.r.h("wait", "ABC-1", "owner", "diagnosis")
        self.assertEqual(self.result()["verdict"], "elsewhere")

    def test_it_says_proven_once_the_reproduction_is(self):
        self.to_gate()
        self.assertEqual(self.owner("go")[0], 0)
        (self.r.run_dir / "intent.md").write_text(INTENT)
        self.r.write("test_greet.py", TEST_GREET)
        prove = ("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--cmd", REPRO)
        self.assertEqual(self.r.h(*prove)[0], 1)  # not fixed yet
        self.assertEqual(self.result()["reproduction"], "not-verified")
        self.r.write("greet.py", FIXED)
        code, out = self.r.h(*prove)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.result()["reproduction"], "proven")

    def test_only_the_harness_writes_it(self):
        self.to_gate()
        code, said = self.r.guard("Write", {"file_path": str(self.path), "content": "{}"})
        self.assertEqual(code, 2, said)
        self.assertIn("result.json", said)

    def test_a_stop_says_its_verdict_to_a_watcher(self):
        for verdict in ("fix", "cannot-reproduce"):
            with self.subTest(verdict):
                self.setUp()
                self.answered(verdict, kind="stop", contract=CONTRACT)
                state = json.loads(self.r.h("state", "ABC-1", "--json")[1])
                self.assertEqual((state["done"], state["status"], state["stopped"]), (True, "stopped", verdict))
                self.assertNotIn("verdict", state)  # a run the owner started by hand shows as before


class DeployedRef(Investigation):
    def bare_start(self):
        code, out = self.r.h("init", "ABC-1", "--investigate")
        self.assertEqual(code, 0, out)
        (self.r.run_dir / "evidence" / "report.txt").write_text("the screen says HI\n")
        return out

    def configure(self, cmd):
        with (self.r.main / ".harness" / "config.toml").open("a") as f:
            f.write(f"\n[release]\ndeployed_ref_cmd = {json.dumps(cmd)}\n")
        self.r.sh("git", "commit", "-qam", "release config")
        self.r.sh("git", "push", "-q", "origin", "main")

    def newer_main(self):
        """Move main past the deployed commit, so the two refs differ."""
        (self.r.main / "README.md").write_text("demo\nnewer\n")
        self.r.sh("git", "commit", "-qam", "newer")
        self.r.sh("git", "push", "-q", "origin", "main")
        return self.r.sh("git", "rev-parse", "HEAD")

    def test_the_release_command_names_the_deployed_ref(self):
        self.newer_main()
        self.configure("echo deployed")
        out = self.bare_start()
        self.assertIn(f"DEPLOYED={self.sha}", out)
        self.assertEqual(self.state("deployed_sha"), self.sha)

    def test_the_flag_wins_over_the_release_command(self):
        newer = self.newer_main()
        self.configure("echo deployed")
        self.start("--deployed", newer[:10])
        self.assertEqual(self.state("deployed_sha"), newer)

    def test_a_ref_git_does_not_know_is_refused(self):
        code, out = self.r.h("init", "ABC-1", "--investigate", "--deployed", "v9.9.9")
        self.assertEqual(code, 2, out)
        self.assertIn("v9.9.9", out)

    def test_without_a_ref_the_check_asks_the_owner_once(self):
        out = self.bare_start()
        self.assertIn("DEPLOYED=unknown", out)
        self.diagnose()
        for _ in range(2):
            code, out = self.check()
            self.assertEqual(code, 3, out)
            self.assertIn("Q1", out)
        self.assertEqual((self.r.run_dir / "clarify.md").read_text().count("## Q"), 1)
        self.assertEqual(self.owner("go")[0], 1)
        code, out = self.r.h("clarify", "ABC-1", "answer", "Q1", "the tag", "--by", "owner",
                             "--source", "session")
        self.assertEqual(code, 0, out)
        code, out = self.r.h("init", "ABC-1", "--deployed", "deployed")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("deployed_sha"), self.sha)
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_a_failing_release_command_falls_back_to_the_question(self):
        self.configure("echo deployed; exit 1")
        out = self.bare_start()
        self.assertIn("DEPLOYED=unknown", out)
        self.assertIn("deployed_ref_cmd", out)
        self.assertEqual(self.state("deployed_sha"), "")

    def test_a_not_code_incident_asks_nothing(self):
        self.bare_start()
        self.diagnose(DIAGNOSIS.replace("Verdict: fix", "Verdict: not-code").replace("Deployed: {sha}\n", ""),
                      contract=None)
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertFalse((self.r.run_dir / "clarify.md").exists())

    def test_the_diagnosis_records_the_resolved_sha(self):
        newer = self.newer_main()
        self.start()
        self.diagnose(DIAGNOSIS.replace("{sha}", newer))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn(self.sha[:12], out)
        self.diagnose(DIAGNOSIS.replace("{sha}", self.sha[:8]))
        self.assertEqual(self.check()[0], 0)

    def test_the_ref_cannot_move_under_an_approved_diagnosis(self):
        newer = self.newer_main()
        self.to_gate()
        self.assertEqual(self.owner("go")[0], 0)
        code, out = self.r.h("init", "ABC-1", "--deployed", newer)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.state("deployed_sha"), self.sha)

    def test_the_flag_belongs_to_an_investigate_run(self):
        code, out = self.r.h("init", "ABC-1", "--deployed", "deployed")
        self.assertEqual(code, 2, out)
        self.assertIn("--investigate", out)


class Reproducing(Investigation):
    """A run past the gate, with its fix and the test for it committed."""

    @remembered
    def approve(self, verdict="fix"):
        self.start()
        self.diagnose(DIAGNOSIS.replace("Verdict: fix", f"Verdict: {verdict}"))
        self.cold_read()
        self.assertEqual(self.owner("go")[0], 0)
        (self.r.run_dir / "intent.md").write_text(INTENT)

    def fix(self, source=FIXED):
        self.r.write("greet.py", source)
        self.r.write("test_greet.py", TEST_GREET)
        self.r.commit("greet.py", "test_greet.py")

    def prove(self, cmd=REPRO, *extra, method="unit", item="A1"):
        args = ("--cmd", cmd) if cmd else ()
        return self.r.h("prove", "ABC-1", item, "--method", method, "--reproduction", *args, *extra)

    def row(self):
        return json.loads((self.r.run_dir / "verify" / "proofs.jsonl").read_text().splitlines()[-1])

    def done(self):
        return self.r.h("done", "ABC-1")[1]


class ReproductionProof(Reproducing):
    def test_red_on_deployed_and_green_on_the_fix_is_a_pass(self):
        self.approve()
        self.fix()
        code, out = self.prove()
        self.assertEqual(code, 0, out)
        self.assertIn("A1 pass", out)
        row = self.row()
        self.assertEqual(row["result"], "pass")
        self.assertEqual(row["deployed"]["sha"], self.sha)
        self.assertEqual(row["deployed"]["carried"], ["test_greet.py"])
        self.assertIn("AssertionError: 'HI' != 'hi'", Path(row["deployed"]["log"]).read_text())
        self.assertIn("OK", Path(row["evidence"]).read_text())
        # ADR 0005: the proof belongs to the fixed tree, not the deployed one.
        self.assertEqual(row["build"], self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD^{tree}"))
        self.assertFalse((self.r.main / ".worktrees" / "_deployed-ABC-1").exists())
        self.assertFalse((self.r.run_dir / "verify" / "flaky.jsonl").exists())
        self.assertIn(row["deployed"]["log"], self.r.h("verify-index", "ABC-1")[1])

    def test_a_check_that_passes_on_deployed_is_never_a_pass(self):
        self.approve()
        self.fix()
        code, out = self.prove("python3 -c \"print('Ran 1 tests')\"")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.row()["result"], "not-verified")
        self.assertIn("passes on the deployed ref", self.row()["note"])

    def test_a_check_that_still_fails_on_the_fix_is_a_fail(self):
        self.approve()
        self.fix("def greet():\n    return 'Hi'\n")
        code, out = self.prove()
        self.assertEqual(code, 1, out)
        row = self.row()
        self.assertEqual(row["result"], "fail")
        self.assertTrue(Path(row["deployed"]["log"]).is_file())
        self.assertTrue(Path(row["evidence"]).is_file())

    def test_a_deployed_run_with_no_tests_proves_nothing(self):
        self.approve()
        self.fix()
        self.prove("python3 -c \"import greet,sys; ok = greet.greet() == 'hi'; "
                   "print('Ran', int(ok), 'tests'); sys.exit(not ok)\"")
        self.assertEqual(self.row()["result"], "not-verified")
        self.assertIn("0 tests", self.row()["note"])

    def test_a_deployed_tree_that_will_not_set_up_proves_nothing(self):
        self.approve()
        self.fix()
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text().replace(
            "[commands]", "[commands]\nsetup = \"grep -q 'hi' greet.py\""))
        self.prove()
        self.assertEqual(self.row()["result"], "not-verified")
        self.assertIn("setup failed", self.row()["note"])

    def test_a_check_that_could_not_load_on_deployed_proves_nothing(self):
        self.approve()
        self.r.write("greet.py", FIXED + "WORD = 'hi'\n")
        self.r.write("test_greet.py", "from greet import WORD\n" + TEST_GREET)
        self.r.commit("greet.py", "test_greet.py")
        # The template leaves tests_ran_regex empty, so nothing else would notice.
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(re.sub(r"(?m)^tests_ran_regex = .*$", 'tests_ran_regex = ""', config.read_text()))
        self.prove()
        self.assertEqual(self.row()["result"], "not-verified")
        self.assertIn("could not load", self.row()["note"])

    def test_a_deployed_run_its_own_output_calls_unverifiable_proves_nothing(self):
        self.approve()
        self.fix()
        self.prove("python3 -c \"import greet,sys; print('Ran 2 tests'); "
                   "ok = greet.greet() == 'hi'; ok or print('failure-class: UNVERIFIABLE'); sys.exit(not ok)\"")
        self.assertEqual(self.row()["result"], "not-verified")
        self.assertIn("UNVERIFIABLE", self.row()["note"])

    def test_only_test_files_are_carried(self):
        self.approve()
        self.fix()
        for rel in ("ProductSpec.py", "src/specs/api.py", "tests/data.txt", "spec/helper.py"):
            self.r.write(rel, "x = 1\n")
        self.prove()
        self.assertEqual(self.row()["deployed"]["carried"],
                         ["spec/helper.py", "test_greet.py", "tests/data.txt"])

    def test_a_declared_secret_is_never_carried(self):
        self.approve()
        self.fix()
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text() + '\n[secrets]\npatterns = ["*.token"]\n')
        self.r.write("tests/prod.token", "x\n")
        self.prove()
        self.assertEqual(self.row()["deployed"]["carried"], ["test_greet.py"])

    def test_it_can_be_recorded_as_not_verified_by_hand(self):
        self.approve()
        self.fix()
        code, out = self.prove("", "--result", "not-verified", "--note", "needs production data")
        self.assertEqual(code, 0, out)
        self.assertTrue(self.row()["reproduction"])

    def test_refusals(self):
        self.to_gate()
        (self.r.run_dir / "intent.md").write_text(INTENT)
        code, out = self.prove()
        self.assertEqual(code, 1, out)
        self.assertIn("diagnosis gate", out)
        self.assertEqual(self.owner("go")[0], 0)
        for cmd, extra, item, method, words in (
                ("", ("--result", "pass"), "A1", "unit", "--cmd"),
                ("true", (), "A2", "static", "unit, e2e or api"),
                ("curl localhost:{port}", (), "A1", "unit", "{port}"),
                ("true", ("--companion",), "A1", "e2e", "--companion")):
            with self.subTest(words=words):
                code, out = self.prove(cmd, *extra, method=method, item=item)
                self.assertNotEqual(code, 0, out)
                self.assertIn(words, out)
        self.assertFalse((self.r.run_dir / "verify" / "proofs.jsonl").exists())

    def test_an_ordinary_run_has_no_reproduction(self):
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        (self.r.run_dir / "intent.md").write_text(INTENT)
        code, out = self.prove()
        self.assertEqual(code, 2, out)
        self.assertNotIn("Reproduction", self.done())


class ReproductionAtDone(Reproducing):
    def test_a_fix_run_owes_the_reproduction(self):
        self.approve()
        self.fix()
        self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", REPRO)
        self.assertIn("FAIL Reproduction", self.done())
        self.prove()
        self.assertIn("PASS Reproduction", self.done())
        self.r.write("greet.py", "# tidy\n" + FIXED)
        self.r.commit("greet.py")
        self.assertIn("FAIL Reproduction", self.done())

    def test_a_proof_against_a_superseded_deployed_ref_does_not_count(self):
        self.approve()
        self.fix()
        self.prove()
        self.assertIn("PASS Reproduction", self.done())
        self.assertEqual(self.owner("redirect", "wrong release")[0], 0)
        newer = self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD")
        self.assertEqual(self.r.h("init", "ABC-1", "--deployed", newer)[0], 0)
        (self.r.run_dir / "diagnosis.md").write_text(DIAGNOSIS.replace("{sha}", newer))
        self.cold_read(n=2)
        self.assertEqual(self.owner("go")[0], 0)
        self.assertIn("FAIL Reproduction", self.done())

    def test_a_failed_reproduction_is_not_forgotten_by_a_new_commit(self):
        self.approve("cannot-reproduce")
        self.fix("def greet():\n    return 'Hi'\n")
        self.assertEqual(self.prove()[0], 1)
        self.r.write("README.md", "demo\nmore\n")
        self.r.commit("README.md")
        self.assertIn("FAIL Reproduction", self.done())

    def test_a_line_about_something_else_is_not_the_disclosure(self):
        self.approve()
        self.fix()
        self.prove("python3 -c \"print('Ran 1 tests')\"")
        (self.r.run_dir / "handoff.md").write_text(
            HANDOFF + "- A1: the Reproduction passes on HEAD; A2 is not verified.\n")
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("Reproduction", out)

    def test_a_not_verified_reproduction_is_disclosed(self):
        self.approve()
        self.fix()
        self.prove("python3 -c \"print('Ran 1 tests')\"")
        self.assertIn("PASS Reproduction", self.done())
        (self.r.run_dir / "handoff.md").write_text(HANDOFF + "- A1: see the proof.\n")
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("Reproduction", out)
        (self.r.run_dir / "handoff.md").write_text(HANDOFF + "- A1: see the proof.\n" + DISCLOSED)
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_cannot_reproduce_go_is_already_not_verified_until_proven(self):
        self.approve("cannot-reproduce")
        self.fix()
        self.assertIn("PASS Reproduction", self.done())
        self.prove()
        (self.r.run_dir / "handoff.md").write_text(HANDOFF)
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 0, out)


class RevertTheCulprit(Reproducing):
    def setUp(self):
        self.r = Repo(files={"greet.py": FIXED})
        self.addCleanup(self.r.close)
        (self.r.main / "greet.py").write_text(BUG)
        self.r.sh("git", "commit", "-qam", "culprit")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.sha = self.r.sh("git", "rev-parse", "HEAD")
        self.r.sh("git", "tag", "deployed")

    def test_a_revert_is_proven_like_any_fix(self):
        self.approve()
        self.r.sh("git", "-C", str(self.r.root), "revert", "--no-edit", self.sha)
        self.r.write("test_greet.py", TEST_GREET)
        self.r.commit("test_greet.py")
        code, out = self.prove()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.row()["result"], "pass")


class AutopilotShowsTheVerdict(unittest.TestCase):
    def test_an_adopted_run_that_ended_without_a_pr_is_delivered_with_its_verdict(self):
        rec = {"status": "adopted", "repo": "demo", "active": True}
        ledger = autopilot.Ledger(Path("/nonexistent/ledger.json"))
        ledger.tickets["ABC-1"] = rec
        state = {"done": True, "verdict": "not-code"}
        events = []
        deps = SimpleNamespace(harness_state=lambda path, tid: state, has_folder=lambda path: True)
        pilot = autopilot.Pass({"repos": {"demo": {"path": "."}}}, ledger, deps)
        pilot.save = lambda: None
        pilot.event = lambda text, notify=False: events.append(text)
        pilot.watch()
        pilot.watch()
        self.assertEqual(events, ["ABC-1 delivered · Verdict not-code"])
        self.assertIn("delivered (not-code)", autopilot.board(ledger))
        state = None  # cleaned up: the board keeps the Verdict
        pilot.watch()
        self.assertIn("delivered (not-code)", autopilot.board(ledger))


if __name__ == "__main__":
    unittest.main()
