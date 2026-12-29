"""PR health: what `gh` says about a PR's checks and mergeability, in one word."""
import json
import os
import sys
import unittest
from unittest import mock

from support import PLUGIN, Repo

sys.path.insert(0, str(PLUGIN / "skills" / "build" / "scripts"))
import pr_health  # noqa: E402

PR = "https://github.com/acme/repo/pull/1"


def run(name, conclusion="", status="COMPLETED"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def status(name, state):
    return {"__typename": "StatusContext", "context": name, "state": state}


class PrHealth(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def read(self, *checks, **pr):
        self.r.gh_state.write_text(json.dumps({"url": PR, "state": "OPEN", "head": "main", "base": "main",
                                               "statusCheckRollup": list(checks), **pr}))
        with mock.patch.dict(os.environ, self.r.env):
            return pr_health.read(self.r.main, PR)

    def test_green(self):
        got = self.read(run("unit", "SUCCESS"), run("docs", "SKIPPED"), run("n", "NEUTRAL"),
                        status("ci/x", "SUCCESS"))
        head = self.r.sh("git", "rev-parse", "origin/main")
        self.assertEqual(got, {"health": "green", "failing": [], "state": "OPEN", "head": getattr(head, "stdout", head).strip(),
                               "base": "main", "checks": 4, "running": 0})

    def test_a_pr_with_no_checks_is_green_and_says_it_has_none(self):
        got = self.read()
        self.assertEqual((got["health"], got["checks"]), ("green", 0))

    def test_any_failed_check_is_red_though_others_still_run(self):
        for bad in (run("unit", "FAILURE"), run("unit", "TIMED_OUT"), run("unit", "STARTUP_FAILURE"),
                    status("unit", "FAILURE"), status("unit", "ERROR")):
            got = self.read(run("lint", "", "IN_PROGRESS"), bad, run("ok", "SUCCESS"))
            self.assertEqual((got["health"], got["failing"]), ("red", ["unit"]), bad)
        self.assertEqual(self.read(run("b", "FAILURE"), run("a", "FAILURE"), run("b", "FAILURE"))["failing"], ["a", "b"])

    def test_unfinished_is_pending(self):
        for waiting in (run("unit", "", "QUEUED"), run("unit", "", "IN_PROGRESS"), status("unit", "PENDING"),
                        status("unit", "EXPECTED")):
            self.assertEqual(self.read(run("ok", "SUCCESS"), waiting)["health"], "pending", waiting)
        for unsaid in ("CANCELLED", "ACTION_REQUIRED", "STALE", "SOMETHING_NEW"):  # it did not pass, so it is not green
            self.assertEqual(self.read(run("ok", "SUCCESS"), run("unit", unsaid))["health"], "pending", unsaid)
        self.assertEqual(self.read(run("ok", "SUCCESS"), mergeable="UNKNOWN")["health"], "pending")

    def test_it_counts_the_checks_that_still_run(self):
        got = self.read(run("unit", "FAILURE"), run("lint", "", "IN_PROGRESS"), run("e2e", "", "QUEUED"),
                        status("ci/x", "PENDING"), status("ci/y", "EXPECTED"), run("docs", "CANCELLED"), run("ok", "SUCCESS"))
        self.assertEqual((got["health"], got["checks"], got["running"]), ("red", 7, 4))  # a cancelled one never finishes

    def test_a_conflict_comes_before_red(self):
        got = self.read(run("unit", "FAILURE"), mergeable="CONFLICTING")
        self.assertEqual((got["health"], got["failing"]), ("conflicted", ["unit"]))

    def test_what_cannot_be_read_is_none(self):
        self.r.gh_state.write_text("{}")
        with mock.patch.dict(os.environ, self.r.env):
            self.assertIsNone(pr_health.read(self.r.main, PR))
        for cmd in ("echo nonsense", "/nowhere/gh"):
            with mock.patch.dict(os.environ, {**self.r.env, "HARNESS_GH": cmd}):
                self.assertIsNone(pr_health.read(self.r.main, PR), cmd)


if __name__ == "__main__":
    unittest.main()
