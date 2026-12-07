"""jac-6 gap closure 15: a test that fails and then passes on retry is recorded as flaky."""
import json
import sys
import unittest
from pathlib import Path

from support import Repo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "build" / "scripts"))
import flaky  # noqa: E402

NAME = "test_greet.Greet.test_hi"
INTENT = "risk areas: none\n\n## Acceptance\n- A1 [unit] greet\n- A2 [static] readme\n"
# Fails the first time and passes afterwards. The marker sits in the run folder, so the build is unchanged.
RUNNER = """import sys
from pathlib import Path
marker = Path(__file__).resolve().parents[2] / "task" / "ABC-1" / "ran-once"
if not marker.exists():
    marker.write_text("x")
    print("FAIL: test_hi (test_greet.Greet.test_hi)")
    sys.exit(1)
print("Ran 3 tests")
"""
TEST_FILE = "class Greet:\n    def test_hi(self):\n        pass\n"


class Flaky(unittest.TestCase):
    def open(self, files=None):
        r = Repo(test_cmd="python3 runner.py", files={"runner.py": RUNNER, **(files or {})})
        self.addCleanup(r.close)
        code, out = r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        (r.run_dir / "intent.md").write_text(INTENT)
        return r

    def rows(self, r):
        path = r.run_dir / "verify" / "flaky.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def fail_then_pass(self, r):
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 0, out)
        return out

    def test_fail_then_pass_writes_a_flaky_row(self):
        r = self.open()
        self.assertIn(f"FLAKY {NAME}", self.fail_then_pass(r))
        self.assertEqual([row["test"] for row in self.rows(r)], [NAME])
        self.assertIn(f"**flaky** checks test: {NAME}", (r.run_dir / "journal.md").read_text())

    def test_a_passing_subset_does_not_clear_the_failure(self):
        r = self.open()
        prove = ("prove", "ABC-1", "A1", "--method", "unit", "--cmd")
        self.assertEqual(r.h(*prove, "python3 runner.py")[0], 1)
        self.assertEqual(r.h(*prove, "python3 runner.py --subset")[0], 0)
        self.assertEqual(r.h(*prove, "python3 runner.py")[0], 0)
        self.assertEqual([row["test"] for row in self.rows(r)], [NAME])

    def test_a_pass_after_a_code_change_is_a_fix(self):
        r = self.open()
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        r.write("fix.py", "x = 1\n")
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(self.rows(r), [])

    def test_prove_retry_records_the_test(self):
        r = self.open()
        prove = ("prove", "ABC-1", "A1", "--method", "unit", "--cmd", "python3 runner.py")
        self.assertEqual(r.h(*prove)[0], 1)
        self.assertEqual(r.h(*prove)[0], 0)
        self.assertEqual([(row["test"], row["where"]) for row in self.rows(r)], [(NAME, "A1")])

    def test_done_lists_it_and_the_gate_passes_outside_the_diff(self):
        r = self.open({"test_greet.py": TEST_FILE})
        self.fail_then_pass(r)
        out = r.h("done", "ABC-1")[1]
        self.assertIn(f"FLAKY {NAME}", out)
        self.assertIn("PASS no flaky test from this run", out)

    def test_done_refuses_when_the_run_changed_the_file(self):
        for before in (None, {"test_greet.py": TEST_FILE}):
            with self.subTest(added=before is None):
                r = self.open(before)
                r.write("test_greet.py", TEST_FILE + "# touched\n")
                r.commit("test_greet.py")
                self.fail_then_pass(r)
                out = r.h("done", "ABC-1")[1]
                self.assertIn("FAIL no flaky test from this run", out)
                self.assertIn("this run changed test_greet.py", out)

    def test_handoff_and_pr_body_must_name_it(self):
        r = self.open()
        self.fail_then_pass(r)
        handoff = r.run_dir / "handoff.md"
        body = r.run_dir / "pr-body.md"
        handoff.write_text("## Needs you\nNothing needs you. Good to ship.\n\n## Decided for you\n- Done.\n"
                           "- ENV_FLAKY 0 TEST_FAIL 0\n")
        body.write_text("## What\nx\n## Proof\n- A1 ok\n- A2 ok\n## Notes\n-\n")
        self.assertIn(f"flaky test missing from handoff: {NAME}", r.h("handoff-check", "ABC-1")[1])
        pr = ("pr", "ABC-1", "--title", "t", "--body-file", str(body))
        self.assertIn(f"does not name flaky test {NAME}", r.h(*pr)[1])
        for path in (handoff, body):
            path.write_text(path.read_text() + f"- Flaky: {NAME}\n")
        self.assertNotIn("flaky", r.h("handoff-check", "ABC-1")[1])
        code, out = r.h(*pr)
        self.assertEqual(code, 0, out)


class Names(unittest.TestCase):
    def test_runner_formats(self):
        cases = {
            "FAILED tests/test_a.py::test_x - assert 1": "tests/test_a.py::test_x",
            "ERROR: test_x (pkg.test_a.A)": "pkg.test_a.A.test_x",
            "    --- FAIL: TestAdd/zero (0.00s)": "TestAdd/zero",
            "test math::tests::adds ... FAILED": "math::tests::adds",
            "Test Case '-[AppTests.BuyTests testFee]' failed (0.1 seconds).": "AppTests.BuyTests testFee",
            "Test case 'BuyTests.testFee()' failed on 'iPhone' (0.1 seconds)": "BuyTests.testFee()",
            "✘ Test fee() failed after 0.1 seconds with 1 issue.": "fee()",
            " FAIL  src/a.test.ts > math > adds": "src/a.test.ts > math > adds",
            " FAIL  src/a.test.js\n  ● math › adds": "src/a.test.js > math › adds",
        }
        for output, name in cases.items():
            self.assertEqual(flaky.failed_tests(output), [name], output)

    def test_file_matching(self):
        yes = [
            ("tests/test_a.py::test_x", "tests/test_a.py", ""),
            ("src/a.test.ts > adds", "web/src/a.test.ts", ""),
            ("BuyTests.testFee()", "AppTests/BuyTests.swift", "func testFee() {}"),
            ("TestAdd/zero", "add_test.go", "func TestAdd(t *testing.T) {}"),
            ("math::tests::adds", "src/math.rs", "fn adds() {}"),
            ("smoke path works", "e2e/a.e2e.ts", "it('smoke path works', run)"),
        ]
        for test, rel, text in yes:
            self.assertTrue(flaky.in_file(test, rel, text), test)
        self.assertFalse(flaky.in_file("BuyTests.testFee()", "SellTests.swift",
                                       "class SellTests { func testFee() {} }"))
        self.assertFalse(flaky.in_file("tests/test_a.py::test_x", "tests/test_b.py", "def test_x(): pass"))


if __name__ == "__main__":
    unittest.main()
