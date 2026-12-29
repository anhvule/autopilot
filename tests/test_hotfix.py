"""Incident investigation 06: the base is confirmed at the gate, and a Hotfix targets the release branch."""
import json
import unittest

from support import remembered
from test_investigate import CONTRACT, DIAGNOSIS, FIXED, INTENT, PR_BODY, Investigation

HOTFIX = DIAGNOSIS.replace("Verdict: fix\n", "Verdict: fix\nBase: hotfix\n")
TEMPLATE = '\n[release]\nbranch_template = "release/{major}.{minor}"\n'


class Release(Investigation):
    """Production runs v1.4.2; main has moved on and still has the bug."""

    template = TEMPLATE

    def setUp(self):
        super().setUp()
        self.main_sha = self.released(self.template)

    @remembered
    def released(self, template):
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text() + template)
        self.r.sh("git", "tag", "v1.4.2")
        (self.r.main / "later.txt").write_text("unreleased work\n")
        self.r.sh("git", "add", "later.txt", ".harness")
        self.r.sh("git", "commit", "-q", "-m", "later")
        self.r.sh("git", "push", "-q", "origin", "main")
        return self.r.sh("git", "rev-parse", "HEAD")

    def release_branch(self, name="release/1.4", at="v1.4.2"):
        self.r.sh("git", "push", "-q", "origin", f"{at}^{{commit}}:refs/heads/{name}")

    @remembered
    def to_gate(self, text=HOTFIX, deployed="v1.4.2"):
        self.start("--deployed", deployed)
        self.diagnose(text)
        self.cold_read()

    def go(self, *extra):
        return self.r.owner("go", "yes, go", *extra)

    def wt(self, *args):
        return self.r.sh("git", "-C", str(self.r.root), *args)

    def remote_branches(self):
        out = self.r.sh("git", "ls-remote", "--heads", "origin")
        return sorted(line.split("refs/heads/")[1] for line in out.splitlines())

    def commit_fix(self):
        (self.r.root / "greet.py").write_text(FIXED)
        self.wt("commit", "-q", "-am", "fix greet")
        (self.r.run_dir / "intent.md").write_text(INTENT)
        (self.r.run_dir / "pr-body.md").write_text(PR_BODY)

    def pr(self):
        return self.r.h("pr", "ABC-1", "--title", "ABC-1: greet", "--body-file",
                        str(self.r.run_dir / "pr-body.md"))

    def gh(self):
        return json.loads(self.r.gh_state.read_text())

    def questions(self):
        path = self.r.run_dir / "clarify.md"
        return path.read_text() if path.exists() else ""


class Gate(Release):
    def test_go_confirms_the_proposed_hotfix_and_cuts_it_at_the_deployed_sha(self):
        self.release_branch()
        self.to_gate()
        code, out = self.go()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("base_kind"), "hotfix")
        self.assertEqual(self.state("branch"), "hotfix/ABC-1")
        self.assertEqual(self.state("base_sha"), self.sha)
        self.assertEqual(self.state("base"), "release/1.4")
        self.assertEqual(self.wt("rev-parse", "HEAD"), self.sha)
        self.assertEqual(self.wt("branch", "--show-current"), "hotfix/ABC-1")
        self.assertEqual(self.r.sh("git", "branch", "--list", "harness/abc-1"), "")

    def test_a_main_based_fix_is_an_ordinary_run(self):
        for text in (DIAGNOSIS, DIAGNOSIS.replace("Verdict: fix\n", "Verdict: fix\nBase: main\n")):
            with self.subTest(text=text[:60]):
                self.setUp()
                self.to_gate(text)
                code, out = self.go()
                self.assertEqual(code, 0, out)
                self.assertEqual(self.state("base_kind"), "main")
                self.assertEqual(self.state("branch"), "harness/abc-1")
                self.assertEqual(self.state("base"), "main")
                self.assertEqual(self.state("base_sha"), self.main_sha)
                self.commit_fix()
                code, out = self.pr()
                self.assertEqual(code, 0, out)
                self.assertEqual((self.gh()["base"], self.gh()["head"]), ("main", "harness/abc-1"))
                self.assertEqual(self.questions(), "")

    def test_the_owner_may_choose_the_other_base(self):
        self.release_branch()
        self.to_gate(DIAGNOSIS)
        code, out = self.go("--base", "hotfix")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("base_kind"), "hotfix")
        self.assertEqual(self.wt("rev-parse", "HEAD"), self.sha)
        self.assertEqual(self.r.owner("redirect", "use main")[0], 0)
        code, out = self.go("--base", "main")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("branch"), "harness/abc-1")
        self.assertEqual(self.state("base"), "main")
        self.assertEqual(self.wt("rev-parse", "HEAD"), self.main_sha)

    def test_base_is_refused_outside_a_building_go(self):
        self.to_gate()
        self.assertEqual(self.r.owner("stop", "no", "--base", "main")[0], 2)
        self.assertEqual(self.state("gate"), "")

    def test_an_unknown_or_double_base_line_fails_the_check(self):
        self.start("--deployed", "v1.4.2")
        for bad in ("Base: prod\n", "Base: main\nBase: hotfix\n"):
            self.diagnose(DIAGNOSIS.replace("Verdict: fix\n", "Verdict: fix\n" + bad))
            code, out = self.check()
            self.assertEqual(code, 1, out)
            self.assertIn("Base", out)

    def test_a_hotfix_contract_must_be_true_on_the_deployed_ref(self):
        self.start("--deployed", "v1.4.2")
        self.diagnose(HOTFIX, CONTRACT.replace("greet.py:2", "later.txt:1"))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("later.txt", out)

    def test_go_refuses_to_move_a_branch_that_has_commits(self):
        self.to_gate(DIAGNOSIS)
        self.commit_fix()
        code, out = self.go("--base", "hotfix")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.state("gate"), "")
        self.assertEqual(self.state("branch"), "harness/abc-1")

    def test_go_never_resets_a_hotfix_branch_that_already_exists(self):
        self.r.sh("git", "branch", "hotfix/ABC-1", self.main_sha)
        self.to_gate()
        code, out = self.go()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.r.sh("git", "rev-parse", "hotfix/ABC-1"), self.main_sha)


class Target(Release):
    def test_the_draft_pr_targets_the_release_branch(self):
        self.release_branch()
        self.to_gate()
        self.assertEqual(self.go()[0], 0)
        self.commit_fix()
        before = self.remote_branches()
        code, out = self.pr()
        self.assertEqual(code, 0, out)
        gh = self.gh()
        self.assertEqual((gh["base"], gh["head"], gh["isDraft"]), ("release/1.4", "hotfix/ABC-1", True))
        self.assertEqual(self.remote_branches(), sorted([*before, "hotfix/ABC-1"]))

    def test_a_missing_release_branch_is_a_blocking_question_and_is_never_created(self):
        self.to_gate()
        code, out = self.go()
        self.assertEqual(code, 3, out)
        self.assertIn("release/1.4", out)
        self.assertEqual(self.state("gate"), "go")
        self.assertIn("blocking: true", self.questions())
        self.commit_fix()
        code, out = self.pr()
        self.assertEqual(code, 3, out)
        self.assertEqual(self.questions().count("## Q"), 1)
        self.assertEqual(self.remote_branches(), ["main"])
        self.assertFalse(self.r.gh_state.exists())
        self.release_branch()  # the owner creates it
        code, out = self.pr()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.gh()["base"], "release/1.4")

    def test_the_owner_names_the_branch(self):
        self.release_branch("production")
        self.to_gate()
        self.assertEqual(self.go()[0], 3)
        code, out = self.r.h("init", "ABC-1", "--release-branch", "production")
        self.assertEqual(code, 0, out)
        self.assertNotIn("BLOCKED", out)
        self.assertEqual(self.state("base"), "production")

    def test_a_release_branch_without_the_deployed_commit_is_not_targeted(self):
        self.r.sh("git", "checkout", "-q", "--orphan", "other")
        self.r.sh("git", "commit", "-q", "-m", "unrelated")
        self.release_branch(at="other")
        self.r.sh("git", "checkout", "-q", "main")
        self.to_gate()
        code, out = self.go()
        self.assertEqual(code, 3, out)
        self.assertIn("does not contain", out)

    def test_the_run_branch_is_not_a_release_branch(self):
        self.to_gate()
        self.assertEqual(self.go()[0], 3)
        code, out = self.r.h("init", "ABC-1", "--release-branch", "hotfix/ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("BLOCKED", out)
        self.assertEqual(self.remote_branches(), ["main"])

    def test_a_bad_or_misplaced_release_branch_argument(self):
        self.assertEqual(self.r.h("init", "ABC-1", "--release-branch", "release/1.4")[0], 2)
        for bad in ("-x", "a b", "release/*"):
            code, out = self.r.h("init", "ABC-1", "--investigate", f"--release-branch={bad}")
            self.assertEqual(code, 2, out)

    def test_a_template_that_needs_a_version_asks_when_the_ref_has_none(self):
        self.release_branch()
        self.to_gate(deployed=self.sha)
        code, out = self.go()
        self.assertEqual(code, 3, out)
        self.assertIn("cannot be filled", out)


class NoTemplate(Release):
    template = ""

    def test_without_a_template_a_hotfix_asks(self):
        self.to_gate()
        code, out = self.go()
        self.assertEqual(code, 3, out)
        self.assertIn("branch_template", out)


if __name__ == "__main__":
    unittest.main()
