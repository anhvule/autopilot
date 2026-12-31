"""Live trial 1 fixes 03: a repo whose config the Verifier would refuse is told so before a run starts."""
import os
import sys
import unittest
from unittest.mock import patch

from support import AGENT_ENVS, HARNESS, Repo

sys.path.insert(0, str(HARNESS.parent))
import verification  # noqa: E402

CONFIG = ".harness/config.toml"


class Policy(unittest.TestCase):
    """A repo that says what it is, with its harness files on this machine only."""
    policy = ""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        for name in AGENT_ENVS:
            self.r.env.pop(name, None)
        env = patch.dict(os.environ, {"HARNESS_HOME": self.r.env["HARNESS_HOME"], "PATH": self.r.env["PATH"]})
        env.start()
        self.addCleanup(env.stop)
        self.config = self.r.main / CONFIG
        self.r.sh("git", "rm", "-rq", "--cached", ".harness")
        self.r.sh("git", "commit", "-q", "-m", "no harness files")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.config.write_text(self.config.read_text().replace("[repo]\n", f'[repo]\npolicy = "{self.policy}"\n'))

    def commit(self, push=True):
        self.r.sh("git", "add", "-f", ".harness")
        self.r.sh("git", "commit", "-q", "-m", "harness files")
        if push:
            self.r.sh("git", "push", "-q", "origin", "main")

    def approve(self):
        code, out = self.r.h("approve-config")
        self.assertEqual(code, 0, out)

    def refused(self, *words, args=("ABC-1",)):
        code, out = self.r.h("init", *args)
        self.assertEqual(code, 1, out)
        for word in words:
            self.assertIn(word, out)
        self.assertFalse((self.r.main / "task" / "ABC-1").exists())
        self.assertFalse((self.r.main / ".worktrees").exists())

    def starts(self):
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("NEW ABC-1", out)


class Solo(Policy):
    policy = "solo"
    SAID = "WARN committed config"

    def test_an_untracked_config_is_named_by_bootstrap_and_doctor(self):
        code, out = self.r.h("bootstrap", "--policy", "solo")
        self.assertEqual(code, 0, out)
        line = next(line for line in out.splitlines() if line.startswith("UNCOMMITTED"))
        out = self.r.h("doctor")[1]
        warned = next(line for line in out.splitlines() if line.startswith(self.SAID))
        for text in (line, warned):
            self.assertIn("Solo repo", text)
            self.assertIn(f"origin/main has no {CONFIG}", text)
            self.assertIn("commit", text)
            self.assertNotIn("approve-config", text)

    def test_no_run_starts_until_the_config_is_on_the_base(self):
        self.refused("Solo repo", f"origin/main has no {CONFIG}", "commit")
        self.refused("Solo repo", args=("--adhoc", "tidy-logs"))
        self.commit(push=False)  # the Verifier reads the remote
        self.refused("Solo repo", "push")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.starts()
        self.assertNotIn(self.SAID, self.r.h("doctor")[1])
        self.assertNotIn("UNCOMMITTED", self.r.h("bootstrap", "--policy", "solo")[1])

    def test_an_approved_copy_does_not_stand_in_for_the_commit(self):
        """Spec decision 4: a Solo repo commits its harness files."""
        self.approve()
        self.refused("Solo repo", "commit")

    def test_a_config_merged_elsewhere_counts_before_this_checkout_has_fetched_it(self):
        clone = self.r.main.parent / "clone"
        self.r.sh("git", "clone", "-q", str(self.r.origin), str(clone))
        (clone / ".harness").mkdir()
        (clone / CONFIG).write_text(self.config.read_text())
        self.r.sh("git", "add", ".harness", cwd=clone)
        self.r.sh("git", "commit", "-q", "-m", "harness files", cwd=clone)
        self.r.sh("git", "push", "-q", "origin", "main", cwd=clone)
        self.assertNotIn(self.SAID, self.r.h("doctor")[1])
        self.starts()

    def test_a_run_that_has_started_goes_on(self):
        self.commit()
        self.starts()
        self.r.sh("git", "rm", "-rq", "--cached", ".harness")
        self.r.sh("git", "commit", "-q", "-m", "gone")
        self.r.sh("git", "push", "-q", "origin", "main")
        code, out = self.r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("RESUME ABC-1", out)


class Team(Policy):
    policy = "team"

    def test_no_run_starts_until_the_owner_approved_a_config(self):
        self.refused(f"no copy of {CONFIG} is approved", "harness approve-config")
        self.approve()
        self.starts()

    def test_an_altered_approval_starts_nothing(self):
        self.approve()
        stored = verification.config_path(self.r.main)
        stored.write_text(stored.read_text().replace("Ran 3 tests", "Ran 4 tests"))
        self.refused("does not match its keyed hash", "harness approve-config")

    def test_a_config_changed_since_the_approval_still_starts(self):
        """The Verifier uses the approved copy: that is a warning, as before."""
        self.approve()
        self.config.write_text(self.config.read_text() + "# later\n")
        self.assertIn("WARN approved config — the approved copy is behind", self.r.h("doctor")[1])
        self.starts()

    def test_a_config_committed_on_the_base_needs_no_approval(self):
        self.commit()
        self.assertNotIn("WARN approved config", self.r.h("doctor")[1])
        self.starts()


del Policy

if __name__ == "__main__":
    unittest.main()
