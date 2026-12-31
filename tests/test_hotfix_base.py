"""The Verifier measures a Hotfix from the release branch its PR targets (live-trial-1-fixes 02)."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from support import AGENT_ENVS, CONFIG, FAKE_CLAUDE, HARNESS
from test_ci import WithCI
from test_forward_port import Port
from test_recheck import Base
from test_verifier import Claimed

sys.path.insert(0, str(HARNESS.parent))
import ci_pass  # noqa: E402
import hotfix  # noqa: E402
import verification  # noqa: E402

KEY = "[release] branch_template"
TEMPLATE = 'branch_template = "release/{major}.{minor}"'
LINT = "lint = \"if [ -e broken ]; then echo 'error: broken is there'; exit 1; fi\"\n"
PAY = "def amount(a):\n    return a * 100\n"
OLD = {"severity": "P1", "file": "pay.py", "line": 2, "summary": "amount() is wrong", "origin": "pre-existing"}


class OntoRelease:
    """Moves a delivered run's commit onto a release branch that holds work main does not have."""

    def onto_release(self, name="release/1.4"):
        def git(*args):
            return self.r.sh("git", "-C", str(self.r.root), *args)

        fix = git("rev-parse", "HEAD")
        git("switch", "-q", "-c", "shipped", "origin/main")
        for rel, text in {"suite.txt": "Ran 9 tests\n", "pay.py": PAY, "Dockerfile": "FROM scratch\n", "broken": "x\n"}.items():
            self.r.write(rel, text)
        self.release = self.r.commit("suite.txt", "pay.py", "Dockerfile", "broken")
        git("switch", "-q", "-c", "hotfix/ABC-1")
        git("cherry-pick", fix)
        git("push", "-q", "origin", "hotfix/ABC-1", f"{self.release}:refs/heads/{name}")
        self.gh(head="hotfix/ABC-1", base=name)

    def release_moves(self, name="release/1.4"):
        """Another Hotfix is merged into the release after this one left it. Returns the branch's new tip."""
        self.r.sh("git", "fetch", "-q", "origin")
        tree = self.r.sh("git", "rev-parse", f"{self.release}^{{tree}}")
        tip = self.r.sh("git", "commit-tree", tree, "-p", self.release, "-m", "another hotfix")
        self.r.sh("git", "push", "-q", "origin", f"{tip}:refs/heads/{name}")
        return tip


class Hotfix(OntoRelease, Base):
    extra = LINT + f"\n[release]\n{TEMPLATE}\n"
    target = "release/1.4"

    def prepare(self):
        super().prepare()
        self.onto_release(self.target)

    def says(self, *findings):
        self.plan.write_text(json.dumps({"fresh": {"findings": findings}}))

    def calls(self):
        path = Path(f"{self.plan}.calls")
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def review(self):
        [row] = self.record()["reviews"]
        return row


class Measured(Hotfix):
    def test_a_forward_port_the_owner_settled_with_nothing_holds_nothing_up(self):
        self.r.force_state(kind="investigate", base_kind="hotfix", gate="go", verdict="fix", forward_port_choice="nothing")
        code, out = self.verify()
        self.assertEqual((code, self.r.h("state", "ABC-1", "--get", "status")[1].strip()), (0, "delivered"), out)

    def test_it_is_reviewed_and_counted_from_the_release_branch(self):
        tip = self.release_moves()
        out = self.passes()
        self.assertIn("TESTS 9 on the PR head, 9 on the base", out)
        self.assertIn(f"MEASURED from release/1.4 at {self.release[:12]}", out)
        self.assertIn("KNOWN-RED lint", out)  # it fails on the release too, and not on main
        [call] = self.calls()  # and no security review for the release's Dockerfile
        self.assertEqual((call["kind"], call["RANGE"]), ("fresh", f"{self.release}..{self.head()}"))
        record = self.record()
        self.assertEqual((record["base"], record["base_sha"], record["fork"]), ("release/1.4", tip, self.release))
        self.assertEqual(record["config"], "origin/main")

    def test_a_test_the_hotfix_dropped_is_seen(self):
        self.push("suite.txt", "Ran 7 tests\n")  # more than main has
        self.fails("test count 7 is below base 9")

    def test_a_finding_on_a_line_of_the_release_is_listed_and_does_not_block(self):
        self.says(OLD)
        self.assertIn("V1-F1 P1 pre-existing, does not block: pay.py:2 amount() is wrong", self.passes())
        self.assertEqual([f["origin"] for f in self.review()["findings"]], ["pre-existing"])

    def test_a_finding_on_a_line_the_hotfix_changed_blocks(self):
        self.push("pay.py", PAY.replace("100", "10"))
        self.says(OLD)
        self.fails("V1-F1 P1 open")

    def test_a_record_from_before_still_reads(self):
        self.passes()
        first = self.head()
        old = {k: v for k, v in self.record().items() if k not in ("fork", "mac")}
        verification.save(self.r.main, {**old, "base": "main"})
        self.assertTrue(verification.passing(self.r.main, "ABC-1", first))
        self.push("note.txt")
        self.passes()
        self.assertEqual(self.calls()[-1]["RANGE"], f"{first}..{self.head()}")


class Refused(Hotfix):
    """The owner's to settle: the run cannot change the trusted config, and nothing is spent on the claim."""

    def refused(self, *words):
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        for said in (KEY, *words):
            self.assertIn(said, out)
        self.assertNotIn("SENT BACK", out)
        self.assertEqual((self.state("status"), self.calls(), self.record()["checks"]), ("claimed-done", [], []))
        self.assertEqual(self.record()["fork"], "")

    def test_a_target_the_template_cannot_give(self):
        for name in ("release/next", "release/1.4-mine", "production"):
            with self.subTest(name=name):
                self.r.sh("git", "push", "-q", "origin", f"{self.release}:refs/heads/{name}")
                self.gh(base=name)
                self.refused(f"the PR targets {name}", "release/{major}.{minor}", "origin/main")

    def test_the_main_checkouts_template_is_not_asked(self):
        self.r.sh("git", "push", "-q", "origin", f"{self.release}:refs/heads/mine")
        self.gh(base="mine")
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text().replace("release/{major}.{minor}", "mine"))
        self.refused("the PR targets mine")


class NoTemplate(Refused):
    extra = LINT
    test_a_target_the_template_cannot_give = test_the_main_checkouts_template_is_not_asked = None

    def test_no_template_refuses_every_release_branch(self):
        self.refused("the PR targets release/1.4", "is not set", "origin/main")


class TeamRepo(Hotfix):
    """The base has no config, so the template is the approved copy's."""

    def test_the_approved_copy_decides(self):
        self.r.sh("git", "rm", "-q", "--cached", ".harness/config.toml")
        self.r.sh("git", "commit", "-q", "-m", "team repo")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.assertEqual(self.r.h("approve-config")[0], 0)
        self.passes()
        self.assertEqual(self.record()["fork"], self.release)
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text().replace(TEMPLATE, ""))
        self.assertEqual(self.r.h("approve-config")[0], 0)
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn(f"`{KEY}` is not set in the copy the owner approved", out)


class Ordinary(Claimed):
    def test_a_claim_against_the_base_is_measured_from_the_base(self):
        self.claim()
        fork = self.r.sh("git", "rev-parse", "origin/main")
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertNotIn("MEASURED", out)
        record = self.record()
        self.assertEqual((record["base"], record["base_sha"], record["fork"]), ("main", fork, fork))


class SameCommit(Port):
    def test_done_and_the_verifier_compare_with_the_same_commit(self):
        self.hotfix()
        self.finish_the_hotfix()
        self.assertEqual((self.port()[0], self.prove_port()[0], self.port_pr()[0]), (0, 0, 0))
        code, out = self.done()
        self.assertEqual(code, 0, out)
        (self.r.main / "other.txt").write_text("another hotfix\n")  # the release moves on, past the deployed commit
        self.r.sh("git", "switch", "-q", "--detach", "v1.4.2")
        self.r.sh("git", "add", "other.txt")
        self.r.sh("git", "commit", "-q", "-m", "another hotfix")
        self.release_branch(at="HEAD")
        self.r.sh("git", "switch", "-q", "main")
        for name in AGENT_ENVS:
            self.r.env.pop(name, None)
        self.r.env.update(HARNESS_CLAUDE=str(FAKE_CLAUDE), FAKE_CLAUDE=str(Path(self.r.tmp.name) / "reviewers.json"))
        proc = subprocess.Popen(["sleep", "300"])
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        started = subprocess.run(["ps", "-o", "lstart=", "-p", str(proc.pid)], capture_output=True, text=True,
                                 env={**os.environ, "LC_ALL": "C"}).stdout.strip()
        (self.r.run_dir / ".lock").write_text(
            f"pid: {proc.pid}\nstarted: {started}\nsession_pid: {proc.pid}\nsession_started: {started}\n")
        out = self.r.h("verify", "ABC-1")[1]
        with patch.dict(os.environ, {"HARNESS_HOME": self.r.env["HARNESS_HOME"], "PATH": self.r.env["PATH"]}):
            record = verification.load(self.r.main, "ABC-1", self.head)
        self.assertEqual((record["fork"], record["base"]), (self.state("base_sha"), "release/1.4"), out)
        self.assertEqual({row["from"] for row in record["reviews"]}, {self.sha})


class InCI(OntoRelease, WithCI):
    config = f"[release]\n{TEMPLATE}\n"

    def setUp(self):
        super().setUp()
        self.claim()
        self.onto_release()

    def test_ci_measures_from_the_release_branch_too(self):
        code, log = self.ci()
        self.assertEqual(code, 0, log)
        record = ci_pass.parse(log)
        self.assertEqual((record["base"], record["fork"]), ("release/1.4", self.release))

    def test_ci_refuses_a_target_the_template_cannot_give(self):
        self.r.sh("git", "push", "-q", "origin", f"{self.release}:refs/heads/mine")
        code, log = self.ci(base="mine")
        self.assertEqual(code, 1, log)
        self.assertIn("nothing was checked: the PR targets mine", log)
        self.assertIn(KEY, log)


class Names(unittest.TestCase):
    def test_a_name_fits_only_when_the_template_can_give_it(self):
        for template, name, fits in (
                ("release/{major}.{minor}", "release/1.4", True),
                ("release/{major}.{minor}", "release/1.4.2", False),
                ("release/{major}.{minor}", "xrelease/1.4", False),
                ("release/{major}.{minor}", "release/1x4", False),
                ("release/{version}", "release/1.1.0", True),
                ("release/{version}", "release/1.1.0/mine", False),
                ("hotfix-of-{ref}", "hotfix-of-v1.4.2", True),
                ("production", "production", True),
                ("production", "productions", False),
                ("{ref}", "anything", False),  # it would fit every name
                ("release/{day}", "release/1", False),
                ("", "release/1.4", False)):
            with self.subTest(template=template, name=name):
                self.assertEqual(hotfix.fits(template, name), fits)

    def test_it_fits_what_the_template_gives(self):
        for template in ("release/{major}.{minor}", "release/{version}", "r-{ref}"):
            self.assertTrue(hotfix.fits(template, hotfix.fill(template, "refs/tags/v1.4.2")), template)


if __name__ == "__main__":
    unittest.main()
