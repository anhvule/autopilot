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

    def fail_named(self, r, cmd="python3 runner.py"):
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", cmd)[0], 1)

    def done(self, r):
        return r.h("done", "ABC-1")[1]

    def test_a_reworded_command_does_not_shake_off_the_failure(self):
        r = self.open()
        prove = ("prove", "ABC-1", "A1", "--method", "unit", "--cmd")
        self.fail_named(r)
        r.write("notes.md", "unrelated\n")
        r.write("other.py", "x = 1\n")
        self.assertEqual(r.h(*prove, "python3 runner.py --other-words")[0], 0)
        out = self.done(r)
        self.assertIn("FAIL no flaky test from this run", out)
        self.assertIn(f"{NAME} failed in A1 under `python3 runner.py`", out)
        # Spacing is not a different command, and its pass settles it.
        self.assertEqual(r.h(*prove, "python3  runner.py")[0], 0)
        self.assertIn("PASS no flaky test from this run", self.done(r))

    def test_a_change_to_the_failing_test_settles_it(self):
        r = self.open({"test_greet.py": TEST_FILE})
        self.fail_named(r)
        self.assertIn("run it again", self.done(r))
        r.write("test_greet.py", TEST_FILE + "# touched\n")
        self.assertNotIn("run it again", self.done(r))
        (r.root / "test_greet.py").unlink()
        self.assertNotIn("run it again", self.done(r))

    def test_a_pass_after_a_change_that_reaches_no_test_is_still_flaky(self):
        r = self.open()
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        r.write("notes.md", "unrelated\n")
        r.commit("notes.md")
        self.assertIn(f"FLAKY {NAME}", r.h("checks", "ABC-1")[1])
        self.assertEqual([row["test"] for row in self.rows(r)], [NAME])

    def test_a_document_that_code_names_can_be_the_fix(self):
        r = self.open({"reads.py": 'open("notes.md")\n'})
        self.assertEqual(r.h("checks", "ABC-1")[0], 1)
        r.write("notes.md", "the text the test wants\n")
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(self.rows(r), [])

    def test_a_full_checks_run_covers_a_focused_one(self):
        r = Repo(test_cmd="python3 runner.py {files}", files={"runner.py": RUNNER})
        self.addCleanup(r.close)
        r.h("init", "abc-1")
        self.assertEqual(r.h("checks", "ABC-1", "--files", "a.py")[0], 1)
        self.assertIn("run it again", self.done(r))
        self.assertIn(f"FLAKY {NAME}", r.h("checks", "ABC-1")[1])
        self.assertNotIn("run it again", self.done(r))

    def test_a_retry_pass_that_names_no_test_blocks_done(self):
        r = self.open({"runner.py": RUNNER.replace("FAIL: test_hi (test_greet.Greet.test_hi)", "it broke")})
        self.assertIn("named no test", self.fail_then_pass(r))
        for _ in range(2):  # a later pass does not make it go away
            out = self.done(r)
            self.assertIn("FAIL no flaky test from this run", out)
            self.assertIn("checks test: `python3 runner.py` failed, then passed", out)
            self.assertNotIn("FLAKY", out)
            r.write("fix.py", "x = 1\n")
            self.assertEqual(r.h("checks", "ABC-1")[0], 0)

    NAMELESS = {"runner.py": RUNNER.replace("FAIL: test_hi (test_greet.Greet.test_hi)", "it broke")}
    CMD = "python3 runner.py"

    def test_done_names_the_commands_that_accept_a_nameless_retry_pass(self):
        r = self.open(self.NAMELESS)
        self.fail_then_pass(r)
        which = f"accept-retry-pass '{self.CMD}' --build {self.rows(r)[0]['build'][:12]}"
        out = self.done(r)
        self.assertIn(f'`harness owner-token ABC-1 {which} --note "<their words>"`, then `harness owner ABC-1 {which}`', out)

    def test_the_owner_accepts_one_nameless_retry_pass_and_a_later_one_still_blocks(self):
        r = self.open(self.NAMELESS)
        self.fail_then_pass(r)
        build = self.rows(r)[0]["build"][:12]
        code, out = r.owner("accept-retry-pass", self.CMD, "--build", build, "--note", "the network was down")
        self.assertEqual(code, 0, out)
        [row] = self.rows(r)
        self.assertEqual((row["cmd"], row["test"], row["accepted"]), (self.CMD, "", "the network was down"))
        self.assertTrue(row["accepted_at"])
        self.assertIn("PASS no flaky test from this run", self.done(r))
        for command, name in ((("handoff-check", "ABC-1"), "handoff.md"),
                              (("pr", "ABC-1", "--title", "t", "--body-file", str(r.run_dir / "body.md")), "body.md")):
            path = r.run_dir / name
            path.write_text("## Needs you\nNothing needs you from this run. It is claimed done, not yet verified.\n\n## Decided for you\n- x\n\n## Proof\n")
            self.assertIn("the retry-pass the owner accepted", " ".join(r.h(*command)[1].split()))
            path.write_text(path.read_text() + f"\n`{self.CMD}` failed once, and the owner accepted it.\n")
            self.assertNotIn("the retry-pass the owner accepted", " ".join(r.h(*command)[1].split()))
        # The same command on the same build does it again: a row of its own, and the old answer does not cover it.
        (r.run_dir / "ran-once").unlink()
        self.fail_then_pass(r)
        self.assertEqual([bool(row.get("accepted")) for row in self.rows(r)], [True, False])
        self.assertIn("FAIL no flaky test from this run", self.done(r))
        code, out = r.h("owner", "ABC-1", "accept-retry-pass", self.CMD, "--build", build)
        self.assertEqual(code, 1, out)
        self.assertIn("needs an Owner token", out)

    def test_a_retry_pass_that_names_a_test_cannot_be_accepted(self):
        r = self.open()
        self.fail_then_pass(r)
        [row] = self.rows(r)
        for cmd in ("checks test", NAME):
            for call in (r.token, lambda *args: r.h("owner", "ABC-1", *args)):
                code, out = call("accept-retry-pass", cmd, "--build", row["build"][:12], "--note", "fine")
                self.assertEqual(code, 2, out)
                self.assertIn(f"names a test, {NAME}", out)
        self.assertEqual(self.rows(r), [row])

    def test_an_environment_failure_that_names_no_test_is_not_a_flaky_test(self):
        r = self.open({"runner.py": RUNNER.replace("FAIL: test_hi (test_greet.Greet.test_hi)",
                                                   "failure-class: ENV_FLAKY")})
        self.assertNotIn("named no test", self.fail_then_pass(r))
        self.assertIn("PASS no flaky test from this run", self.done(r))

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
        handoff.write_text("## Needs you\nNothing needs you from this run. It is claimed done, not yet verified.\n\n## Decided for you\n- Done.\n"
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
