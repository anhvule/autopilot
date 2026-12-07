"""JAC-6 gap closure 14: one command per item, and static proofs cite lines."""
import json
import unittest

from support import Repo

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
        self.accepted(f"{CMD} -only-testing:AppTests/T && true",
                      f"{CMD} -only-testing:AppTests/T && echo other")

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
