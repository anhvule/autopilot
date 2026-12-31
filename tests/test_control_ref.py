"""Bug reproduction 02: the Reproduction is proven against a control ref before the gate, and the diff names the Culprit."""
import json
import unittest
from pathlib import Path

from support import PLUGIN, remembered
from test_investigate import BUG, DIAGNOSIS, ENDINGS, FIXED, INTENT, REPRO, TEST_GREET, Investigation

UNSETTLED = "\n## Culprit\nThe diff did not settle it: two changes touch greet().\n"
NAMED = "\n## Culprit\n- greet() was changed to upper case (greet.py:2)\n"


class Controlled(Investigation):
    """`older` has the bug, `good` does not, and `deployed` has it again."""

    def setUp(self):
        super().setUp()
        self.sha = self.history()
        self.good = self.r.sh("git", "rev-parse", "good")

    @remembered
    def history(self):
        self.r.sh("git", "tag", "older")
        self.commit("good", {"greet.py": FIXED, "gone.py": "HELLO = 'hi'\nBYE = 'bye'\n"})
        (self.r.main / "gone.py").unlink()
        self.commit("deployed", {"greet.py": BUG, "added.py": "NEW = 1\n"})
        self.r.sh("git", "push", "-q", "origin", "main")
        return self.r.sh("git", "rev-parse", "HEAD")

    def commit(self, tag, files):
        for rel, text in files.items():
            (self.r.main / rel).write_text(text)
        self.r.sh("git", "add", "-A", *files, *(["gone.py"] if tag == "deployed" else []))
        self.r.sh("git", "commit", "-q", "-m", tag)
        self.r.sh("git", "tag", "-f", tag)

    @remembered
    def ready(self):
        """Phase 0, with the check written and nothing fixed."""
        self.start()
        self.r.write("test_greet.py", TEST_GREET)

    def prove(self, *extra, cmd=REPRO, good="good", item="A1", method="unit"):
        return self.r.h("prove", "ABC-1", item, "--method", method, "--reproduction", *(("--good", good) if good else ()),
                        *(("--cmd", cmd) if cmd else ()), *extra)

    def row(self):
        return json.loads((self.r.run_dir / "verify" / "control.jsonl").read_text().splitlines()[-1])

    def tidy(self):
        """The check goes out of ROOT until the owner's go."""
        (self.r.root / "test_greet.py").rename(self.r.run_dir / "evidence" / "test_greet.py")

    def wait(self):
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)
        return self.result()

    def result(self):
        return json.loads((self.r.run_dir / "result.json").read_text())

    def passed(self):
        self.ready()
        code, out = self.prove()
        self.assertEqual(code, 0, out)
        self.tidy()


class BothHalves(Controlled):
    def test_red_on_deployed_and_green_on_the_control_ref_is_proven_at_the_gate(self):
        self.ready()
        code, out = self.prove()
        self.assertEqual(code, 0, out)
        self.assertIn("A1 Reproduction pass", out)
        row = self.row()
        self.assertEqual((row["result"], row["control"]["result"]), ("pass", "passed"))
        self.assertEqual((row["deployed"]["sha"], row["control"]["sha"], row["control"]["ref"]),
                         (self.sha, self.good, "good"))
        self.assertIn("AssertionError: 'HI' != 'hi'", Path(row["deployed"]["log"]).read_text())
        self.assertIn("OK", Path(row["control"]["log"]).read_text())
        self.assertIn(f"git diff {self.good[:12]} {self.sha[:12]}", out)
        self.assertFalse((self.r.run_dir / "result.json").exists())  # nobody is at the gate yet
        found = self.wait()
        self.assertEqual((found["reproduction"], found["control"]), ("proven", "passed"))

    def test_it_is_evidence_of_that_ref_and_no_proof_of_the_runs_build(self):
        self.passed()
        self.assertNotIn("build", self.row())
        self.assertIn(self.good[:12], Path(self.row()["control"]["log"]).name)
        self.assertFalse((self.r.run_dir / "verify" / "proofs.jsonl").exists())
        self.assertEqual([p.name for p in (self.r.main / ".worktrees").iterdir() if p.name.startswith("_")], [])

    def test_a_check_that_fails_on_both_is_also_present_and_no_failure(self):
        self.ready()
        code, out = self.prove(good="older")
        self.assertEqual(code, 0, out)
        self.assertIn("also present", out)
        self.assertEqual((self.row()["result"], self.row()["control"]["result"]), ("also present", "failed"))
        found = self.wait()
        self.assertEqual((found["reproduction"], found["control"]), ("not-verified", "failed"))
        self.assertIn("also present on older", found["notes"])

    def test_a_check_that_passes_on_deployed_is_not_run_on_the_control_ref(self):
        self.ready()
        code, out = self.prove(cmd="python3 -c \"print('Ran 1 tests')\"")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.row()["result"], self.row()["control"]["result"]), ("not-verified", "not-run"))
        self.assertIn("passes on the deployed ref", self.row()["note"])
        self.assertEqual(self.wait()["control"], "not-run")

    def test_a_check_that_cannot_load_on_the_control_ref_says_nothing_about_it(self):
        self.ready()
        self.r.write("test_greet.py", "import added\n" + TEST_GREET)
        self.assertEqual(self.prove()[0], 0)
        self.assertEqual((self.row()["result"], self.row()["control"]["result"]), ("not-verified", "not-run"))
        self.assertIn("the control ref", self.row()["note"])
        self.assertEqual(self.wait()["reproduction"], "not-verified")

    def test_the_last_try_counts_and_a_gate_that_is_open_shows_it(self):
        self.ready()
        self.assertEqual(self.wait()["control"], "not-run")
        self.prove()
        self.assertEqual(self.result()["control"], "passed")
        self.prove(good="older")
        self.assertEqual((self.result()["reproduction"], self.result()["control"]), ("not-verified", "failed"))

    def test_refusals(self):
        self.ready()
        for extra, given, words in (
                ((), {"good": "v9.9.9"}, "v9.9.9"), ((), {"good": "deployed"}, "deployed ref itself"),
                ((), {"item": "A2"}, "A1"), ((), {"cmd": ""}, "--cmd"), ((), {"method": "static"}, "unit, e2e or api"),
                ((), {"cmd": "curl localhost:{port}"}, "{port}"), (("--result", "pass"), {}, "--result"),
                (("--evidence", "x"), {}, "--evidence"), (("--forward-port",), {}, "--forward-port"),
                (("--owner-fix", "1"), {}, "--owner-fix"), (("--companion",), {"method": "e2e"}, "--companion")):
            with self.subTest(words=words):
                code, out = self.prove(*extra, **given)
                self.assertNotEqual(code, 0, out)
                self.assertIn(words, out)
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--good", "good", "--cmd", REPRO)
        self.assertEqual(code, 2, out)
        self.assertIn("--reproduction", out)
        self.assertFalse((self.r.run_dir / "verify" / "control.jsonl").exists())

    def test_it_needs_a_deployed_ref_and_an_investigate_run(self):
        self.assertEqual(self.r.h("init", "ABC-1", "--investigate")[0], 0)
        code, out = self.prove()
        self.assertEqual(code, 1, out)
        self.assertIn("--deployed <ref>", out)
        self.setUp()
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        code, out = self.prove()
        self.assertEqual(code, 2, out)
        self.assertIn("not an investigate run", out)

    def test_only_the_harness_writes_it(self):
        self.passed()
        path = self.r.run_dir / "verify" / "control.jsonl"
        code, said = self.r.guard("Write", {"file_path": str(path), "content": "{}"})
        self.assertEqual(code, 2, said)
        self.assertIn("--good", said)


class WhatItIsWorthLater(Controlled):
    def test_a_redirect_asks_for_it_again(self):
        self.passed()
        self.assertEqual(self.owner("redirect", "look at the web app")[0], 0)
        found = self.wait()
        self.assertEqual((found["reproduction"], found["control"]), ("not-verified", "not-run"))

    def test_another_deployed_ref_asks_for_it_again(self):
        self.passed()
        self.assertEqual(self.r.h("init", "ABC-1", "--deployed", "older")[0], 0)
        self.assertEqual(self.wait()["control"], "not-run")

    def test_the_fix_still_owes_its_own_proof_after_the_go(self):
        self.passed()
        self.diagnose(DIAGNOSIS + NAMED)
        self.cold_read()
        code, out = self.owner("go")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.result()["reproduction"], self.result()["control"]), ("proven", "passed"))
        (self.r.run_dir / "intent.md").write_text(INTENT)
        self.assertIn("FAIL Reproduction", self.r.h("done", "ABC-1")[1])
        self.r.write("test_greet.py", TEST_GREET)
        self.assertEqual(self.prove(good="")[0], 1)  # not fixed yet
        self.assertEqual((self.result()["reproduction"], self.result()["control"]), ("not-verified", "passed"))
        self.r.write("greet.py", FIXED)
        self.assertEqual(self.prove(good="")[0], 0)
        self.assertEqual(self.result()["reproduction"], "proven")
        code, out = self.prove()
        self.assertEqual(code, 1, out)
        self.assertIn("without --good", out)

    def test_a_check_left_in_the_worktree_is_said_before_the_gate(self):
        self.ready()
        self.assertEqual(self.prove()[0], 0)
        self.diagnose(DIAGNOSIS.replace("Verdict: fix\n", "Verdict: fix\nBase: hotfix\n") + NAMED)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("test_greet.py", out)
        self.tidy()
        code, out = self.check()
        self.assertEqual(code, 0, out)


class NamesTheCulprit(Controlled):
    def problems(self, section):
        self.diagnose(DIAGNOSIS + section)
        code, out = self.check()
        self.assertEqual(code, 1 if "INVALID" in out else 0, out)
        return out

    def test_a_proven_control_ref_asks_for_the_culprit(self):
        self.passed()
        out = self.problems("")
        self.assertIn("## Culprit", out)
        self.assertIn(f"git diff {self.good[:12]} {self.sha[:12]}", out)
        self.assertIn("DIAGNOSIS OK", self.problems(NAMED))

    def test_each_claim_cites_a_line_of_a_file_the_diff_touches(self):
        self.passed()
        for claim, words in (("- somebody changed it", "cites no"), ("- the readme did it (README.md:1)", "cites no"),
                             ("- greet() did it (evidence/report.txt)", "cites no"),
                             ("- greet() did it (greet.py:99)", "greet.py:99")):
            with self.subTest(claim=claim):
                self.assertIn(words, self.problems(f"\n## Culprit\n{claim}\n"))

    def test_a_line_the_diff_took_away_can_be_cited(self):
        self.passed()
        self.assertIn("DIAGNOSIS OK", self.problems("\n## Culprit\n- the greeting's constant is gone (gone.py:2)\n"))

    def test_it_may_say_that_the_diff_did_not_settle_it(self):
        self.passed()
        self.assertIn("DIAGNOSIS OK", self.problems(UNSETTLED))

    def test_the_result_file_has_it(self):
        self.passed()
        self.diagnose(DIAGNOSIS.replace("Deployed:", "Culprit: #12\nDeployed:") + NAMED)
        self.assertEqual(self.wait()["suspect"].splitlines(), [
            "greet() returns upper case (greet.py:2)", "Culprit: greet() was changed to upper case (greet.py:2)",
            "Culprit: #12"])

    def test_nobody_asks_for_it_when_the_bug_is_on_both(self):
        self.ready()
        self.assertEqual(self.prove(good="older")[0], 0)
        self.tidy()
        self.assertIn("DIAGNOSIS OK", self.problems(""))

    def test_the_glossary_has_the_words(self):
        text = (PLUGIN / "CONTEXT.md").read_text()
        for word in ("**Control ref**:", "**Culprit**:"):
            self.assertIn(word, text)


NEW_FILE = "\n## Culprit\n- the greeting of the new screen is upper case (added.py:1)\n"
BOTH_FILES = NEW_FILE + "- greet() was changed with it (greet.py:2)\n"
WHY = "The new screen came after good."
KEYS = {"verdict", "reproduction", "control", "suspect", "tried", "evidence", "notes"}


class NotApplicable(Controlled):
    """`good` and `older` have no `added.py`: a Culprit in it alone was not there to compare (live-trial-1-fixes 07)."""

    def says(self, *lines, culprit=NEW_FILE, verdict="fix"):
        head = "".join(f"{line}\n" for line in (f"Verdict: {verdict}", *lines))
        self.diagnose(DIAGNOSIS.replace("Verdict: fix\n", head) + culprit)

    def assert_control(self, value, reason=None):
        found = self.wait()
        self.assertEqual((found["control"], found.get("control_reason")), (value, reason))
        self.assertEqual(set(found), KEYS | ({"control_reason"} if reason else set()))
        return found

    def test_a_ref_without_the_culprits_files_is_proposed_as_not_applicable(self):
        self.passed()
        self.says()
        code, out = self.check()
        self.assertEqual(code, 1, out)
        for words in ("good", "added.py", "Control: not applicable, <", "Control: applicable, <"):
            self.assertIn(words, out)

    def test_the_result_has_the_value_and_the_runs_reason(self):
        self.passed()
        self.says(f"Control: not applicable, {WHY}")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.assert_control("not-applicable", WHY)["reproduction"], "proven")

    def test_until_the_run_answers_the_result_says_what_is_missing_and_never_passed(self):
        self.passed()
        self.says()
        found = self.wait()
        self.assertEqual(found["control"], "not-applicable")
        self.assertIn("added.py", found["control_reason"])

    def test_the_run_may_say_that_the_ref_has_the_feature_all_the_same(self):
        self.passed()
        self.says("Control: applicable, greet() was there, in another file.")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assert_control("passed")

    def test_a_ref_with_the_files_is_as_before(self):
        self.passed()
        self.says(culprit=NAMED)
        self.assertEqual(self.check()[0], 0)
        self.assert_control("passed")
        self.says(f"Control: not applicable, {WHY}", culprit=NAMED)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("Control: not applicable", out)
        self.assert_control("passed")

    def test_with_some_of_the_files_there_nobody_asks_and_the_run_may_say_it(self):
        self.passed()
        self.says(culprit=BOTH_FILES)
        self.assertEqual(self.check()[0], 0)
        self.assert_control("passed")
        self.says(f"Control: not applicable, {WHY}", culprit=BOTH_FILES)
        self.assertEqual(self.check()[0], 0)
        self.assert_control("not-applicable", WHY)

    def test_it_is_not_also_present_either(self):
        self.ready()
        self.assertEqual(self.prove(good="older")[0], 0)
        self.tidy()
        self.says(f"Control: not applicable, {WHY}")
        self.assertEqual(self.check()[0], 0)
        self.assertNotIn("also present", self.assert_control("not-applicable", WHY)["notes"])

    def test_a_check_that_could_not_load_there_had_nothing_to_compare(self):
        self.ready()
        self.r.write("test_greet.py", "import added\n" + TEST_GREET)
        self.assertEqual(self.prove()[0], 0)
        self.assertEqual(self.row()["control"]["result"], "not-run")
        self.says(f"Control: not applicable, {WHY}")
        self.assert_control("not-applicable", WHY)

    def test_a_control_ref_that_was_never_run_stays_not_run(self):
        self.ready()
        self.says()
        self.assert_control("not-run")
        self.assertEqual(self.prove(cmd="python3 -c \"print('Ran 1 tests')\"")[0], 0)  # it does not fail on deployed
        self.assert_control("not-run")

    def test_the_line_is_written_once_and_with_a_reason(self):
        self.passed()
        for lines in (("Control: not applicable",), ("Control: applicable",), ("Control: not applicable, ",),
                      (f"Control: not applicable, {WHY}", "Control: applicable, it is there.")):
            with self.subTest(lines=lines):
                self.says(*lines)
                code, out = self.check()
                self.assertEqual(code, 1, out)
                self.assertIn("Control: not applicable, <", out)
                self.assertEqual(self.wait()["control"], "not-applicable")

    def test_the_cold_read_covers_the_line(self):
        self.passed()
        self.says("Control: applicable, greet() was there, in another file.")
        self.cold_read()
        self.says(f"Control: not applicable, {WHY}")
        code, out = self.owner("go")
        self.assertEqual(code, 1, out)
        self.assertIn("changed after the plan-reviewer read it", out)

    def test_the_handoff_says_that_nothing_was_compared(self):
        self.passed()
        self.says(f"Control: not applicable, {WHY}", verdict="not-code")
        self.cold_read()
        self.assertEqual(self.owner("go", "seen")[0], 0)
        self.assertEqual(self.result().get("control_reason"), WHY)
        handoff = self.r.run_dir / "handoff.md"
        handoff.write_text(ENDINGS["not-code"])
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("nothing was compared", out)
        handoff.write_text(ENDINGS["not-code"] + f"- The control is not applicable, nothing was compared: {WHY}\n")
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_the_docs_have_the_words(self):
        for doc, words in (("autopilot/SKILL.md", ("`not-applicable`", "`control_reason`")),
                           ("build/references/investigate.md", ("Control: not applicable, <", "nothing was compared"))):
            text = (PLUGIN / "skills" / doc).read_text()
            for word in words:
                self.assertIn(word, text)


if __name__ == "__main__":
    unittest.main()
