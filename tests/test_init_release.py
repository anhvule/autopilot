"""Incident investigation 08: bootstrap writes release and Probe settings, and doctor checks the Probes."""
import tomllib
import unittest

from support import Repo


class ReleaseSetup(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def bootstrap(self, *sets):
        return self.r.h("bootstrap", "--policy", "solo", *(("--set", *sets) if sets else ()))

    def config(self):
        return tomllib.loads((self.r.main / ".harness" / "config.toml").read_text())

    def script(self, rel="scripts/probe-logs.sh", mode=0o755):
        path = self.r.main / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\necho ok\n")
        path.chmod(mode)

    def doctor(self, *args):
        return self.r.h("doctor", *args)

    def test_the_settings_reach_the_config(self):
        code, out = self.bootstrap("release.deployed_ref_cmd=git describe --tags",
                                   "release.branch_template=release/{major}.{minor}",
                                   "probes.logs=scripts/probe-logs.sh {query}")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.config()["release"], {"deployed_ref_cmd": "git describe --tags",
                                                    "branch_template": "release/{major}.{minor}"})
        self.assertEqual(self.config()["probes"], {"logs": "scripts/probe-logs.sh {query}"})
        self.assertEqual(self.bootstrap()[0], 0)  # a re-run keeps them
        self.assertEqual(self.config()["probes"], {"logs": "scripts/probe-logs.sh {query}"})

    def test_skipping_them_leaves_a_config_that_passes_doctor(self):
        self.assertEqual(self.bootstrap()[0], 0)
        self.assertEqual(self.config()["probes"], {})
        self.assertEqual(self.config()["release"], {"deployed_ref_cmd": "", "branch_template": ""})
        code, out = self.doctor("--full")
        self.assertEqual(code, 0, out)
        self.assertNotIn("probe", out)

    def test_an_empty_value_removes_a_probe(self):
        self.bootstrap("probes.logs=scripts/probe-logs.sh {query}")
        self.assertEqual(self.bootstrap("probes.logs=")[0], 0)
        self.assertEqual(self.config()["probes"], {})

    def test_a_probe_that_could_never_run_is_refused(self):
        for bad in ("probes.logs=scripts/probe-logs.sh", "probes.a.b=x {query}", "probes.a b=x {query}",
                    "probes.logs=x '{query}"):
            with self.subTest(bad=bad):
                code, out = self.bootstrap(bad)
                self.assertEqual(code, 2, out)

    def test_doctor_reports_a_probe_whose_script_is_missing(self):
        for command in ("scripts/probe-logs.sh {query}", "python3 scripts/probe_logs.py {query}",
                        "sh -e scripts/probe-logs.sh {query}", "no-such-tool-here {query}"):
            with self.subTest(command=command):
                self.assertEqual(self.bootstrap(f"probes.logs={command}")[0], 0)
                code, out = self.doctor()
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL probe scripts", out)
                self.assertIn("logs:", out)

    def test_doctor_passes_a_probe_that_can_run(self):
        self.script()
        self.script("scripts/probe_logs.py", mode=0o644)
        for command in ("scripts/probe-logs.sh {query}", "python3 scripts/probe_logs.py --since 1h {query}",
                        "python3 -m json.tool {query}", "printf {query}"):
            with self.subTest(command=command):
                self.assertEqual(self.bootstrap(f"probes.logs={command}")[0], 0)
                code, out = self.doctor()
                self.assertIn("PASS probe scripts", out)

    def test_doctor_reports_a_script_that_is_not_executable(self):
        self.script(mode=0o644)
        self.bootstrap("probes.logs=scripts/probe-logs.sh {query}")
        self.assertIn("not executable", self.doctor()[1])

    def test_only_the_ios_and_api_adapters_suggest_a_probe(self):
        for adapter, name in (("ios", "probes.crashes="), ("api", "probes.logs="), ("generic", "")):
            with self.subTest(adapter=adapter):
                code, out = self.r.h("detect", "--adapter", adapter)
                self.assertEqual(code, 0, out)
                tomllib.loads(out)  # still pasteable
                if name:
                    self.assertIn(name, out)
                    self.assertIn("{query}", out)
                else:
                    self.assertNotIn("probes", out)


if __name__ == "__main__":
    unittest.main()
