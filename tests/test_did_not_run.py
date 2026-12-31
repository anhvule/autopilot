"""A check whose command never got to judge the code is no failure (live-trial-1-fixes 01)."""
import json
import unittest

from support import Repo
from test_harness import NONE_INTENT, PASSING_TEST, write_commands

REFUSED = "python3 runner.py --only Suite(one)"  # the shell does not take the parentheses
# Each run adds a line to runs.txt, then prints `says.txt` and exits with `code.txt`.
RUNNER = """\
from pathlib import Path
with open("runs.txt", "a") as f:
    f.write("x\\n")
print(Path("says.txt").read_text())
raise SystemExit(int(Path("code.txt").read_text()))
"""
RUN = "python3 runner.py"
WORDS = "the command did not run"


class DidNotRun(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        (self.r.run_dir / "intent.md").write_text(NONE_INTENT)
        self.r.write("runner.py", RUNNER)
        self.says("Ran 3 tests")
        write_commands(self.r, RUN)

    def says(self, text, code=0):
        self.r.write("says.txt", text + "\n")
        self.r.write("code.txt", str(code))
        (self.r.root / "runs.txt").unlink(missing_ok=True)

    def runs(self):
        path = self.r.root / "runs.txt"
        return len(path.read_text().splitlines()) if path.exists() else 0

    def state(self):
        return self.r.h("state", "ABC-1")[1]

    def checks(self, expected, *args):
        code, out = self.r.h("checks", "ABC-1", *args)
        self.assertEqual(code, expected, out)
        return out

    def prove(self, cmd, expected=1):
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", cmd)
        self.assertEqual(code, expected, out)
        return out

    def recorded(self, name="test"):
        data = json.loads((self.r.run_dir / "verify" / "checks.json").read_text())
        return next(res for res in data["results"] if res["name"] == name)

    def not_counted(self, out):
        self.assertIn(WORDS, out)
        for text in (out, self.state(), (self.r.run_dir / "journal.md").read_text()):
            self.assertNotRegex(text, r"(BUILD|TEST)_FAIL|RUNTIME_BROKEN")
        self.assertNotIn("waiting: owner", self.state())
        self.assertIn("did not run", (self.r.run_dir / "journal.md").read_text())

    def test_a_command_the_shell_refused(self):
        write_commands(self.r, REFUSED)
        for _ in range(4):  # more often than a Retry cap allows
            out = self.checks(1)
            self.assertIn("syntax error", out.lower())
            self.not_counted(out)
        self.assertIn("syntax error", self.recorded()["did_not_run"].lower())
        self.assertEqual(self.runs(), 0)

    def test_a_program_that_is_not_there(self):
        write_commands(self.r, PASSING_TEST, typecheck="no-such-compiler --strict")
        out = self.checks(1)
        self.not_counted(out)
        self.assertIn("PASS test", out)
        self.assertIn("no-such-compiler", self.recorded("typecheck")["did_not_run"])

    def test_a_run_of_no_test_is_tried_once_more(self):
        for text, code in (("Ran 0 tests", 0), ("Ran 0 tests", 5), ("a log in another format", 0),
                           ("==== no tests ran in 0.01s ====", 5)):
            with self.subTest(text=text, code=code):
                self.says(text, code)
                out = self.checks(1)
                self.assertEqual(self.runs(), 2)
                self.assertIn("0 tests ran", out)
                self.not_counted(out)
                self.assertTrue(self.recorded()["did_not_run"])

    def test_the_evidence_is_the_first_error_line(self):
        self.says("Command line invocation:\nxcodebuild: error: no such destination\nsecond error: later")
        self.assertIn("xcodebuild: error: no such destination", self.checks(1))
        self.assertEqual(self.recorded()["did_not_run"], "xcodebuild: error: no such destination")

    def test_a_second_try_that_runs_is_the_result(self):
        self.r.write("runner.py", RUNNER.replace('print(Path("says.txt").read_text())',
                                                 'print("Ran 3 tests" if len(open("runs.txt").readlines()) > 1 else "")'))
        out = self.checks(0)
        self.assertIn("PASS test", out)
        self.assertNotIn("FLAKY", out)
        self.assertNotIn("did_not_run", self.recorded())

    def test_a_pass_after_it_is_no_flaky_test(self):
        self.says("Ran 0 tests")
        self.checks(1)
        self.says("Ran 3 tests")
        self.assertNotIn("FLAKY", self.checks(0))
        self.assertFalse((self.r.run_dir / "verify" / "flaky.jsonl").exists())

    def test_it_leaves_the_count_alone_also_right_after_a_clear(self):
        self.says("evidence-line", 1)
        for expected in (1, 1, 3):
            self.checks(expected)
        self.assertEqual(self.r.owner("clear")[0], 0)
        for cmd in (REFUSED, RUN):
            self.says("Ran 0 tests")
            write_commands(self.r, cmd)
            self.assertIn(WORDS, self.checks(1))
            self.assertIn(WORDS, self.prove(cmd))
            self.assertIn("fail_TEST_FAIL: 3", self.state())
            self.assertNotIn("waiting: owner", self.state())
        self.says("evidence-line", 1)
        self.assertIn("TEST_FAIL 4", self.checks(3))

    def test_a_proof(self):
        for cmd in (REFUSED, RUN):
            with self.subTest(cmd=cmd):
                self.says("Ran 0 tests")
                self.not_counted(self.prove(cmd))
                self.assertEqual(self.runs(), 0 if cmd == REFUSED else 2)
                row = json.loads((self.r.run_dir / "verify" / "proofs.jsonl").read_text().splitlines()[-1])
                self.assertEqual(row["result"], "fail")  # the item is still not proven
                self.assertTrue(row["did_not_run"])
                self.assertIn(WORDS, row["note"])

    def test_a_failure_of_the_code_is_run_once_and_counts(self):
        for n, text in enumerate(("Ran 3 tests\nFAIL: test_one", "a compile error, and no count"), 1):
            self.says(text, 1)
            out = self.checks(1)
            self.assertIn(f"TEST_FAIL {n}", out)
            self.assertNotIn("did not run", out)
            self.assertEqual(self.runs(), 1)
            self.assertNotIn("did_not_run", self.recorded())

    def test_a_class_the_adapter_names_wins(self):
        self.says("failure-class: ENV_BLOCKED\nno simulator\nRan 0 tests", 1)
        out = self.checks(1)
        self.assertIn("BLOCKED test", out)
        self.assertNotIn(WORDS, out)
        self.assertEqual(self.runs(), 1)


if __name__ == "__main__":
    unittest.main()
