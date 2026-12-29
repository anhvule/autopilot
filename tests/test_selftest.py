"""selftest.py --jobs: files run in separate, isolated processes, and any failure fails the suite."""
import subprocess
import sys
import tempfile
import textwrap
import json
import re
import unittest
from pathlib import Path

SELFTEST = Path(__file__).resolve().parents[1] / "selftest.py"
PASSING = """
    import os, tempfile, unittest
    from pathlib import Path
    class T(unittest.TestCase):
        def test_{name}(self):
            # The same file in the home and the temp folder: shared folders would collide.
            for folder in (Path.home(), Path(tempfile.gettempdir())):
                (folder / "lock").touch(exist_ok=False)
"""


class Files(unittest.TestCase):
    """Test files in a folder of their own, and selftest.py run on them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name, body):
        (self.dir / f"{name}.py").write_text(textwrap.dedent(body))

    def run_it(self, *args):
        p = subprocess.run([sys.executable, str(SELFTEST), "--tests", str(self.dir), *args],
                           capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr


class ParallelSelftest(Files):
    def test_jobs_run_each_file_in_its_own_home_and_print_the_slowest(self):
        self.write("test_one", PASSING.format(name="one"))
        self.write("test_two", PASSING.format(name="two"))
        code, out = self.run_it("--jobs", "2")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test_one 1 tests", out)
        self.assertIn("PASS test_two 1 tests", out)
        self.assertIn("SLOWEST 2", out)
        self.assertIn("test_two.T.test_two", out)

    def test_one_failing_file_fails_the_suite_and_shows_its_output(self):
        self.write("test_one", PASSING.format(name="one"))
        self.write("test_bad", """
            import unittest
            class T(unittest.TestCase):
                def test_bad(self):
                    self.fail("the reason")
        """)
        code, out = self.run_it("--jobs", "2")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test_bad", out)
        self.assertIn("the reason", out)
        self.assertIn("FAILED test_bad", out)

    def test_a_file_that_dies_or_runs_nothing_fails(self):
        self.write("test_dies", "import os; os._exit(0)")
        self.write("test_empty", "")
        code, out = self.run_it("--jobs", "2")
        self.assertEqual(code, 1, out)
        self.assertIn("FAILED test_dies, test_empty", out)

    def test_no_flag_runs_in_this_process(self):
        self.write("test_one", """
            import unittest
            class T(unittest.TestCase):
                def test_one(self):
                    pass
        """)
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn("Ran 1 test", out)
        self.assertNotIn("SLOWEST", out)

    def test_an_unknown_file_name_is_refused(self):
        self.write("test_one", "")
        code, out = self.run_it("test_gone")
        self.assertEqual(code, 2, out)
        self.assertIn("no test file test_gone", out)


class Shards(Files):
    """`--shard K/N` runs a part of the files, and `--total` passes only when the parts were all of them."""

    def setUp(self):
        super().setUp()
        self.reports = self.dir / "reports"
        self.reports.mkdir()
        for name in ("one", "two", "three"):
            self.write(f"test_{name}", PASSING.format(name=name))

    def shard(self, k, n=2):
        return self.run_it("--jobs", "2", "--shard", f"{k}/{n}", "--report", str(self.reports / f"{k}.json"))

    def total(self):
        return self.run_it("--total", str(self.reports))

    def test_the_shards_of_this_repo_are_every_file_each_once(self):
        root = SELFTEST.parent
        found = sorted([p.stem for p in (root / "tests").glob("test*.py")] + ["autopilot", "tower"])
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import selftest\n"
                "tests = selftest.root / 'tests'\n"
                "print(json.dumps([selftest.shards(tests, selftest.files(tests), n) for n in range(1, 9)]))")
        p = subprocess.run([sys.executable, "-c", code, str(root)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        for n, parts in enumerate(json.loads(p.stdout), 1):
            self.assertEqual(len(parts), n)
            self.assertTrue(all(parts))
            self.assertEqual(sorted(name for part in parts for name in part), found)

    def test_all_shards_pass_and_the_total_is_printed(self):
        ran = []
        for k in (1, 2):
            code, out = self.shard(k)
            self.assertEqual(code, 0, out)
            ran += [line.split()[1] for line in out.splitlines() if line.startswith("PASS ")]
        self.assertEqual(sorted(ran), ["test_one", "test_three", "test_two"])
        code, out = self.total()
        self.assertEqual(code, 0, out)
        self.assertIn("Ran 3 tests in 3 files over 2 shards", out)

    def test_a_shard_without_a_report_fails_the_total(self):
        self.assertEqual(self.total()[0], 1)
        self.shard(1)
        code, out = self.total()
        self.assertEqual(code, 1, out)
        self.assertIn("no shard ran", out)

    def test_a_failing_shard_fails_the_total_too(self):
        self.write("test_two", "import unittest\nclass T(unittest.TestCase):\n    def test_x(self): self.fail('no')\n")
        self.assertEqual(sorted(self.shard(k)[0] for k in (1, 2)), [0, 1])
        code, out = self.total()
        self.assertEqual(code, 1, out)
        self.assertIn("FAILED test_two", out)

    def test_a_file_that_ran_twice_or_that_nobody_knows_fails_the_total(self):
        for k in (1, 2):
            self.shard(k)
        report = self.reports / "1.json"
        (self.reports / "3.json").write_text(report.read_text())
        self.assertIn("ran more than once", self.total()[1])
        self.assertEqual(self.total()[0], 1)
        (self.reports / "3.json").write_text(json.dumps({"ran": {"test_gone": 1}, "failed": []}))
        code, out = self.total()
        self.assertEqual(code, 1, out)
        self.assertIn("test_gone", out)

    def test_a_file_that_ran_no_test_fails_the_total(self):
        for k in (1, 2):
            self.shard(k)
        report = self.reports / "1.json"
        found = json.loads(report.read_text())
        name = next(iter(found["ran"]))
        found["ran"][name] = 0
        report.write_text(json.dumps(found))
        code, out = self.total()
        self.assertEqual(code, 1, out)
        self.assertIn(f"{name} ran no test", out)

    def test_a_shard_that_cannot_be_is_refused(self):
        for bad in ("0/2", "3/2", "1/4", "1", "a/b"):
            code, out = self.run_it("--jobs", "1", "--shard", bad)
            self.assertEqual(code, 2, f"{bad}: {out}")
        self.assertEqual(self.run_it("--jobs", "1", "--shard", "1/2", "test_one")[0], 2)
        self.assertEqual(self.run_it("--shard", "1/2")[0], 2)  # without --jobs there is no report to count


class Workflow(unittest.TestCase):
    """The job a branch rule asks for is still called `selftest`, and nothing but a pass of every shard passes it."""

    def setUp(self):
        self.text = (SELFTEST.parent / ".github" / "workflows" / "selftest.yml").read_text()
        _, _, self.gate = self.text.partition("\n  selftest:\n")

    def test_the_gate_runs_whatever_became_of_the_shards_and_asks_for_success(self):
        self.assertIn("needs: shard\n", self.gate)
        self.assertIn("if: always()\n", self.gate)  # without it a failed shard skips this job, and a skip passes a rule
        self.assertIn('test "${{ needs.shard.result }}" = success', self.gate)
        self.assertIn("selftest.py --total", self.gate)

    def test_every_shard_of_the_split_is_in_the_matrix(self):
        shards = json.loads(re.search(r"shard: (\[.*\])", self.text).group(1))
        [n] = re.findall(r"--shard \$\{\{ matrix\.shard \}\}/(\d+)", self.text)
        self.assertEqual(shards, list(range(1, int(n) + 1)))


class Ports(unittest.TestCase):
    def test_no_two_files_share_a_port_range(self):
        code = ("import json, sys, tempfile, pathlib; sys.path.insert(0, sys.argv[1]); import selftest\n"
                "tmp = pathlib.Path(tempfile.mkdtemp())\n"
                "envs = [selftest.job_env(tmp / str(n), n) for n in range(3)]\n"
                "print(json.dumps([[int(e['HARNESS_API_BASE_PORT']), int(e['HARNESS_API_BASE_INSPECTOR'])] for e in envs]))")
        root = Path(__file__).resolve().parents[1]
        p = subprocess.run([sys.executable, "-c", code, str(root)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        starts = [port for pair in json.loads(p.stdout) for port in pair]
        self.assertEqual(starts, sorted(starts))
        self.assertTrue(all(b - a >= 50 for a, b in zip(starts, starts[1:])), starts)


if __name__ == "__main__":
    unittest.main()
