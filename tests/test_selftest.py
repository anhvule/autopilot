"""selftest.py --jobs: files run in separate, isolated processes, and any failure fails the suite."""
import subprocess
import sys
import tempfile
import textwrap
import json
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


class ParallelSelftest(unittest.TestCase):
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
