import json
import sys
import tempfile
import unittest
from pathlib import Path

from support import HARNESS, Repo

sys.path.insert(0, str(HARNESS.parent))
from adapters import generic  # noqa: E402
import harness  # noqa: E402

INTENT = """\
# ABC-1 intent

## Acceptance
- A1 [unit] greet() returns "hi"
- A2 [sim] greeting shows on screen
"""

# A test script that is red on base with a fixed failure. Prints a count so it is not "0 tests ran".
RED = "import sys\nprint('Ran 2 tests')\nprint('FAIL: test_legacy_rounding (took 0.31s)')\nsys.exit(1)\n"


class Detect(unittest.TestCase):
    def detect(self, files):
        with tempfile.TemporaryDirectory() as d:
            for rel, text in files.items():
                (Path(d) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / rel).write_text(text)
            return generic.detect(Path(d))

    def test_node_pnpm_vitest(self):
        found = self.detect({"package.json": json.dumps({"scripts": {
            "test": "vitest run", "lint": "eslint .", "typecheck": "tsc --noEmit"}}), "pnpm-lock.yaml": ""})
        self.assertEqual((found["test"], found["lint"], found["typecheck"]),
                         ("pnpm test", "pnpm lint", "pnpm typecheck"))
        self.assertEqual(found["runner"], "vitest")
        self.assertEqual(generic.count_tests(found["tests_ran_regex"], " Tests  12 passed (12)"), 12)
        self.assertEqual(generic.count_tests(found["tests_ran_regex"], " Tests  1 failed | 12 passed (13)"), 13)

    def test_node_npm_without_typecheck_script_uses_tsc(self):
        found = self.detect({"package.json": json.dumps({"scripts": {"test": "jest"}}), "tsconfig.json": "{}"})
        self.assertEqual(found["typecheck"], "npx tsc --noEmit")
        self.assertEqual(found["test"], "npm run test")
        self.assertEqual(generic.count_tests(found["tests_ran_regex"], "Tests:       1 failed, 7 passed, 8 total"), 8)

    def test_python_uv_pytest_ruff_mypy(self):
        found = self.detect({"pyproject.toml": "[tool.ruff]\n[tool.mypy]\n[tool.pytest.ini_options]\n", "uv.lock": ""})
        self.assertEqual(found["test"], "uv run pytest -q")
        self.assertEqual(found["lint"], "uv run ruff check .")
        self.assertEqual(found["typecheck"], "uv run mypy .")
        self.assertEqual(generic.count_tests(found["tests_ran_regex"], "==== 5 passed in 0.2s ===="), 5)
        self.assertEqual(generic.count_tests(found["tests_ran_regex"], "==== 2 failed, 5 passed in 0.2s ===="), 7)

    def test_python_without_uv_runs_pytest_as_a_module(self):
        # The bare `pytest` binary leaves the repo root off sys.path, so `from calc import x` fails.
        found = self.detect({"pyproject.toml": "[tool.pytest.ini_options]\n", "tests/test_x.py": ""})
        self.assertEqual(found["test"], "python3 -m pytest -q")

    def test_go_and_rust(self):
        go = self.detect({"go.mod": "module x\n"})
        self.assertEqual(generic.count_tests(go["tests_ran_regex"], "=== RUN A\n--- PASS: A\n    --- PASS: A/b\nok x"), 2)
        self.assertEqual(generic.count_tests(go["tests_ran_regex"], "=== RUN A\n--- PASS: A\n--- FAIL: B\nok x"), 2)
        rust = self.detect({"Cargo.toml": "[package]\n"})
        self.assertEqual(generic.count_tests(rust["tests_ran_regex"],
                                             "test result: ok. 3 passed; 0 failed\ntest result: ok. 1 passed;"), 4)
        self.assertEqual(generic.count_tests(rust["tests_ran_regex"],
                                             "test result: FAILED. 3 passed; 2 failed; 0 ignored\n"), 5)

    def test_unknown_repo_detects_nothing(self):
        self.assertEqual(self.detect({"notes.txt": "x"})["test"], "")

    def test_detect_command_prints_a_config_block(self):
        r = Repo(files={"pyproject.toml": "[tool.ruff]\n"})
        self.addCleanup(r.close)
        code, out = r.h("detect")
        self.assertEqual(code, 0, out)
        self.assertIn("[commands]", out)
        self.assertIn('lint = "ruff check ."', out)


class CommandProofs(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.r.h("init", "ABC-1")
        (self.r.run_dir / "intent.md").write_text(INTENT)

    def test_unit_pass_must_come_from_a_command(self):
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--result", "pass")
        self.assertEqual(code, 1)
        self.assertIn("use --cmd", out)

    def test_command_exit_decides_and_log_is_the_evidence(self):
        r = self.r
        code, out = r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", "python3 -c \"import sys; sys.exit(1)\"")
        self.assertEqual(code, 1)
        self.assertIn("PROOF A1 fail", out)
        code, out = r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", "python3 -c \"print('Ran 0 tests')\"")
        self.assertIn("0 tests ran", out)
        code, out = r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", "python3 -c \"print('Ran 4 tests')\"")
        self.assertEqual(code, 0, out)
        rows = [json.loads(l) for l in (r.run_dir / "verify" / "proofs.jsonl").read_text().splitlines()]
        self.assertTrue(Path(rows[-1]["evidence"]).read_text().startswith("Ran 4 tests"))

    def test_sim_pass_needs_evidence(self):
        code, out = self.r.h("prove", "ABC-1", "A2", "--method", "sim", "--result", "pass")
        self.assertEqual(code, 1)
        self.assertIn("needs --evidence", out)
        shot = self.r.run_dir / "verify" / "a2.png"
        shot.write_bytes(b"png")
        self.assertEqual(self.r.h("prove", "ABC-1", "A2", "--method", "sim", "--result", "pass",
                                  "--evidence", str(shot))[0], 0)


class KnownRed(unittest.TestCase):
    def setUp(self):
        self.r = Repo(test_cmd="python3 red.py", files={"red.py": RED})
        self.addCleanup(self.r.close)
        self.r.h("init", "ABC-1")

    def test_same_failure_on_base_is_known_red_and_must_be_disclosed(self):
        r = self.r
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 1)
        self.assertIn("--baseline", out)
        code, out = r.h("checks", "ABC-1", "--baseline")
        self.assertEqual(code, 0, out)
        self.assertIn("KNOWN-RED test", out)
        self.assertFalse((r.main / ".worktrees" / "_base-ABC-1").exists())
        (r.run_dir / "intent.md").write_text("## Acceptance\n- A1 [static] x\n")
        (r.run_dir / "handoff.md").write_text("## Needs you\nNothing needs you. Good to ship.\n## Decided for you\n- x.\n")
        self.assertIn("known-red", r.h("handoff-check", "ABC-1")[1])

    def test_a_new_failure_is_not_known_red(self):
        r = self.r
        r.write("red.py", RED.replace("test_legacy_rounding", "test_new_thing"))
        r.commit("red.py")
        code, out = r.h("checks", "ABC-1", "--baseline")
        self.assertEqual(code, 1)
        self.assertIn("FAIL test", out)


class WorktreeAtRef(unittest.TestCase):
    """The helper behind `checks --baseline`; later steps run commands on other refs with it."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.r.h("init", "ABC-1")
        self.old = self.r.sh("git", "rev-parse", "HEAD")
        self.r.sh("git", "tag", "-a", "-m", "release", "v1")
        self.r.sh("git", "branch", "release/1")
        (self.r.main / "README.md").write_text("newer\n")
        self.r.sh("git", "commit", "-q", "-am", "newer")
        self.run_ = harness.Run("ABC-1", start=self.r.main)
        self.log = self.r.run_dir / "logs" / "setup-at.log"
        self.path = self.r.main / ".worktrees" / "_at-ABC-1"

    def at(self, ref):
        return harness.worktree_at(self.run_, ref, "at", self.log)

    def assert_gone(self):
        self.assertFalse(self.path.exists())
        self.assertNotIn("_at-ABC-1", self.r.sh("git", "worktree", "list"))

    def test_checks_out_a_sha_tag_or_branch(self):
        for ref in (self.old, "v1", "release/1"):
            with self.subTest(ref=ref):
                with self.at(ref) as root:
                    self.assertEqual(root, self.path)
                    self.assertEqual(self.r.sh("git", "-C", str(root), "rev-parse", "HEAD"), self.old)
                    self.assertEqual((root / "README.md").read_text(), "demo\n")
                self.assert_gone()

    def test_a_failure_inside_still_removes_the_worktree(self):
        with self.assertRaises(RuntimeError):
            with self.at("v1") as root:
                (root / "junk.txt").write_text("untracked")
                raise RuntimeError("boom")
        self.assert_gone()

    def test_an_unknown_ref_is_a_usage_error_and_leaves_nothing(self):
        with self.assertRaises(harness.Usage):
            with self.at("no-such-ref"):
                self.fail("must not run")
        self.assert_gone()

    def test_a_leftover_worktree_is_replaced(self):
        self.r.sh("git", "worktree", "add", "-q", "--detach", str(self.path), "HEAD")
        with self.at("v1") as root:
            self.assertEqual(self.r.sh("git", "-C", str(root), "rev-parse", "HEAD"), self.old)
        self.assert_gone()

    def test_the_worktree_is_prepared_like_the_run_worktree(self):
        self.run_.config["commands"]["setup"] = "echo prepared > setup-marker"
        with self.at("v1") as root:
            self.assertEqual((root / "setup-marker").read_text(), "prepared\n")
        self.assertTrue(self.log.exists())


if __name__ == "__main__":
    unittest.main()
