"""JAC-6 gap closure 14: one command per item, and static proofs cite lines."""
import json
import os
import sys
import unittest

from support import HARNESS, Repo

sys.path.insert(0, str(HARNESS.parent))

INTENT = """\
# ABC-1 intent

Risk areas: none

## Acceptance
- A1 [unit] the month total adds up
- A2 [unit] an empty month is zero
- A3 [static] the total is shown
"""

# The trailing words are argv the script ignores, so a test can vary what a command selects.
CMD = "python3 -c \"print('Ran 1 tests')\""


class Prove(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        code, out = self.r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        (self.r.run_dir / "intent.md").write_text(INTENT)

    def rows(self):
        path = self.r.run_dir / "verify" / "proofs.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def unit(self, item, cmd):
        return self.r.h("prove", "ABC-1", item, "--method", "unit", "--cmd", cmd)

    def static(self, note, *extra):
        return self.r.h("prove", "ABC-1", "A3", "--method", "static", "--result", "pass",
                        "--note", note, *extra)


class OneCommandPerItem(Prove):
    def refused(self, first, second):
        self.assertEqual(self.unit("A1", first)[0], 0)
        code, out = self.unit("A2", second)
        self.assertNotEqual(code, 0, out)
        self.assertIn("A1", out)
        self.assertEqual([row["item"] for row in self.rows()], ["A1"])

    def accepted(self, first, second):
        self.assertEqual(self.unit("A1", first)[0], 0)
        code, out = self.unit("A2", second)
        self.assertEqual(code, 0, out)

    def test_identical_command_is_refused_naming_the_first_item(self):
        self.refused(CMD, CMD)

    def test_spacing_does_not_make_a_command_distinct(self):
        self.refused(CMD, CMD.replace(" -c ", "   -c   "))

    def test_different_only_testing_targets_are_accepted(self):
        self.accepted(f"{CMD} -only-testing:AppTests/MonthTotalTests",
                      f"{CMD} -only-testing:AppTests/EmptyMonthTests")

    def test_same_targets_with_other_flags_are_refused(self):
        self.refused(f"{CMD} -only-testing:AppTests/MonthTotalTests",
                     f"{CMD} -quiet -only-testing AppTests/MonthTotalTests")

    def test_chained_commands_with_different_checks_are_accepted(self):
        self.accepted(f"{CMD} -only-testing:AppTests/T && test -d .",
                      f"{CMD} -only-testing:AppTests/T && test -f README.md")

    def test_different_arguments_are_accepted(self):
        self.accepted(f"{CMD} tests/test_total.py", f"{CMD} tests/test_empty.py")

    def test_the_same_item_may_run_its_command_again(self):
        self.assertEqual(self.unit("A1", CMD)[0], 0)
        self.assertEqual(self.unit("A1", CMD)[0], 0)

    def test_a_new_build_frees_the_command(self):
        self.assertEqual(self.unit("A1", CMD)[0], 0)
        self.r.write("greet.py", "x = 1\n")
        code, out = self.unit("A2", CMD)
        self.assertEqual(code, 0, out)


class SameTestsAreOneCommand(unittest.TestCase):
    """Commands compared the way `prove` compares them, for runners this machine may not have."""

    def pick(self, cmd, adapter="generic"):
        import core
        import same_command
        return same_command.selection(cmd, core.load_adapter(adapter))

    def test_the_same_tests_with_other_flags_are_one_command(self):
        for first, *others in (
            ("pytest tests/test_a.py::test_x", "python3 -m pytest -q --tb short ./tests/test_a.py::test_x",
             "CI=1 uv run pytest -xvs -n4 -p no:cacheprovider tests/test_a.py::test_x > /tmp/log 2>&1",
             "pytest tests/test_a.py::test_x && true", "echo go; pytest tests/test_a.py::test_x | tee log",
             "pytest tests/test_a.py::test_x # for A2"),
            ("pytest -k total", "pytest -ktotal -v", "pytest -k=total"),
            ("pytest a.py b.py", "pytest b.py a.py"),
            ("pytest a.py; pytest b.py", "pytest b.py && pytest a.py -q && pytest a.py"),
            ("python3 -m unittest tests.test_a", "python3 -B -m unittest -v tests/test_a.py"),
            ("npx vitest run src/a.test.ts -t adds", "pnpm vitest src/a.test.ts --reporter verbose -t adds",
             "npx vitest run --retry=1 -t adds src/a.test.ts"),
            ("npx jest a.test.js", "yarn jest --runInBand a.test.js --config other.json"),
            ("go test ./pkg -run TestX", "go test -v -count=1 -run=TestX ./pkg", "go test --run TestX ./pkg/"),
            ("cargo test total", "cargo test total -- --nocapture --test-threads 1"),
            ("swift test --filter AppTests.T", "swift test -c release --filter=AppTests.T"),
            ("xcodebuild test -scheme A -only-testing:T/a", "xcrun xcodebuild test -scheme B -quiet -only-testing T/a",
             "xcodebuild test -only-testing:'T/a()' | xcbeautify"),
            ("curl -f http://127.0.0.1:1/x", "curl -sSf -v -o /dev/null http://127.0.0.1:1/x"),
            ("./check.sh a", "./check.sh a --verbose"),
        ):
            for other in others:
                with self.subTest(first=first, other=other):
                    self.assertEqual(self.pick(first), self.pick(other))

    def test_different_tests_stay_distinct(self):
        for first, other in (
            ("pytest tests/test_a.py", "pytest tests/test_b.py"),
            ("pytest tests/test_a.py", "pytest tests/test_a.py -k total"),
            ("pytest", "pytest -m slow"),
            ("npx vitest run --config unit.ts", "npx vitest run --config e2e.ts"),
            ("go test ./a", "go test ./b"),
            ("cargo test --lib", "cargo test --doc"),
            ("cd a && pytest t.py", "cd b && pytest t.py"),
            ("xcodebuild test -testPlan A", "xcodebuild test -testPlan B"),
            ("curl -f http://127.0.0.1:1/x", "curl -f -X POST http://127.0.0.1:1/x"),
            ("MODE=a ./check.sh", "MODE=b ./check.sh"),
            ("./check.sh < a", "./check.sh < b"),
        ):
            with self.subTest(first=first, other=other):
                self.assertNotEqual(self.pick(first), self.pick(other))

    def test_every_adapter_supplies_the_reduction(self):
        import core
        import adapters
        for name in adapters.NAMES:
            self.assertTrue(callable(core.load_adapter(name).selected_tests), name)

    def test_naming_the_saved_call_does_not_make_a_probe_distinct(self):
        probe = "harness api probe ABC-1 /v1/items --save "
        self.assertEqual(self.pick(probe + "A1", "api"), self.pick(probe + "A2", "api"))
        self.assertNotEqual(self.pick(probe + "A1", "api"),
                            self.pick(probe.replace("items", "users") + "A2", "api"))


class Evidence(Prove):
    def setUp(self):
        super().setUp()
        path = self.r.run_dir / "intent.md"
        path.write_text(INTENT.replace("[static]", "[sim]"))
        self.verify = self.r.run_dir / "verify"

    def sim(self, path):
        return self.r.h("prove", "ABC-1", "A3", "--method", "sim", "--result", "pass", "--evidence", str(path))

    def refused(self, path, why):
        code, out = self.sim(path)
        self.assertEqual(code, 1, out)
        self.assertIn(why, out)
        self.assertEqual(self.rows(), [])

    def test_a_file_outside_the_verify_folder_is_refused(self):
        self.refused(self.r.write("shot.txt", "x"), "is not a file under")
        link = self.verify / "link.txt"
        link.symlink_to(self.r.root / "shot.txt")
        self.refused(link, "is not a file under")
        self.refused(self.verify, "is not a file under")

    def test_an_empty_file_or_the_harness_own_record_is_refused(self):
        (self.verify / "a3.txt").write_text("")
        self.refused(self.verify / "a3.txt", "is empty")
        (self.verify / "INDEX.md").write_text("PASS")
        self.refused(self.verify / "INDEX.md", "own record")

    def test_evidence_from_before_the_last_change_is_refused(self):
        shot = self.verify / "a3.txt"
        shot.write_text("Total")
        self.assertEqual(self.sim(shot)[0], 0)
        os.utime(shot, ns=(shot.stat().st_mtime_ns - 10 ** 9,) * 2)
        self.r.write("view.py", "label = 'Sum'\n")
        code, out = self.sim(shot)
        self.assertEqual(code, 1, out)
        self.assertIn("view.py last changed", out)
        shot.write_text("Sum")
        self.assertEqual(self.sim(shot)[0], 0)

    def test_evidence_from_before_a_deletion_is_refused(self):
        shot = self.verify / "a3.txt"
        shot.write_text("demo")
        os.utime(shot, ns=(shot.stat().st_mtime_ns - 10 ** 9,) * 2)
        (self.r.root / "tickets" / "ABC-1.md").unlink()
        for path in self.r.root.rglob("*"):  # every other file is older than the evidence
            if path.is_file():
                os.utime(path, (1, 1))
        self.refused(shot, "was deleted")

    def test_committing_the_same_tree_keeps_the_evidence(self):
        self.r.write("view.py", "label = 'Sum'\n")
        shot = self.verify / "a3.txt"
        shot.write_text("Sum")
        self.r.commit("view.py")
        self.assertEqual(self.sim(shot)[0], 0)


class StaticCitations(Prove):
    def setUp(self):
        super().setUp()
        self.r.write("view.py", "import os\nlabel = 'Total'\n")

    def assert_refused(self, note):
        code, out = self.static(note)
        self.assertNotEqual(code, 0, out)
        self.assertEqual(self.rows(), [])
        return out

    def test_a_note_without_a_citation_is_refused(self):
        self.assertIn("path:line", self.assert_refused("read the view"))

    def test_a_port_or_a_time_is_not_a_citation(self):
        self.assertIn("path:line", self.assert_refused("served on 127.0.0.1:8000 at 12:30"))

    def test_a_missing_file_is_refused(self):
        self.assertIn("gone.py:1", self.assert_refused("gone.py:1"))

    def test_a_line_past_the_end_is_refused(self):
        self.assertIn("view.py:3", self.assert_refused("view.py:3"))

    def test_one_bad_citation_refuses_the_proof(self):
        self.assert_refused("view.py:2 and view.py:99")

    def test_every_line_of_a_range_or_list_must_exist(self):
        self.assert_refused("view.py:1-99")
        self.assert_refused("view.py:1,99")

    def test_a_range_stores_each_line(self):
        code, out = self.static("view.py:1-2")
        self.assertEqual(code, 0, out)
        self.assertEqual([c["line"] for c in self.rows()[-1]["cites"]], [1, 2])

    def test_a_url_or_ratio_beside_a_citation_is_ignored(self):
        code, out = self.static("view.py:1 (see `http://localhost:8000`) at a 16/9:1 ratio")
        self.assertEqual(code, 0, out)

    def test_an_ignored_file_is_not_part_of_the_build(self):
        self.r.write(".gitignore", "secret.env\n")
        self.r.write("secret.env", "TOKEN=abc\n")
        self.assert_refused("secret.env:1")

    def test_a_path_outside_the_worktree_is_refused(self):
        self.assert_refused("../outside.py:1")

    def test_the_cited_lines_are_stored(self):
        code, out = self.static("the label (view.py:2), after `view.py:1`.")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.rows()[-1]["cites"], [
            {"path": "view.py", "line": 2, "text": "label = 'Total'"},
            {"path": "view.py", "line": 1, "text": "import os"},
        ])

    def test_not_verified_needs_no_citation(self):
        code, out = self.r.h("prove", "ABC-1", "A3", "--method", "static",
                             "--result", "not-verified", "--note", "generated at build time")
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
