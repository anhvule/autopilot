"""pr lifecycle 04: `done` and the Verifier refuse a Stale base. `harness sync` is in test_sync.py."""
import json
import unittest

from test_forward_port import Port
from test_harness import LifecycleBase
from test_verifier import Claimed


def move_base(r, rel, text="theirs\n", msg="theirs"):
    """Somebody else's commit reaches the remote base. The run has not fetched it."""
    (r.main / rel).write_text(text)
    r.sh("git", "add", rel)
    r.sh("git", "commit", "-q", "-m", msg)
    r.sh("git", "push", "-q", "origin", "main")


def notes(r, line):
    """The PR's `## Notes` hold this and nothing else."""
    state = json.loads(r.gh_state.read_text())
    before, rest = state["body"].split("## Notes\n", 1)
    after = rest[rest.index("\n## "):] if "\n## " in rest else ""
    state["body"] = f"{before}## Notes\n{line}\n{after}"
    r.gh_state.write_text(json.dumps(state))


class Done(LifecycleBase):
    GATE = "base is not stale"

    def setUp(self):
        super().setUp()
        self.deliver(self.start())

    def git(self, *args):
        return self.r.sh("git", "-C", str(self.r.root), *args)

    def done(self):
        return self.r.h("done", "ABC-1")

    def test_a_base_that_did_not_move_needs_no_note(self):
        code, out = self.done()
        self.assertEqual(code, 0, out)
        self.assertIn(f"PASS {self.GATE}", out)
        self.assertNotIn("Base moved", out)

    def test_a_base_that_moved_elsewhere_passes_only_with_the_right_count(self):
        move_base(self.r, "other.txt")
        move_base(self.r, "more.txt")
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn(f"FAIL {self.GATE}", out)
        self.assertIn("`Base moved 2 commits, no overlap`", out)
        self.assertEqual(out.count("FAIL"), 1, out)
        for wrong in ("Base moved 1 commits, no overlap", "Base moved 22 commits, no overlap",
                      "Base moved 1 commits, no overlap\n- Base moved 2 commits, no overlap"):
            notes(self.r, wrong)
            self.assertEqual(self.done()[0], 1, wrong)
        for right in ("Base moved 2 commits, no overlap", "- Base moved 2 commits, no overlap."):
            notes(self.r, right)
            code, out = self.done()
            self.assertEqual(code, 0, out)

    def test_an_overlap_that_merges_cleanly_still_fails_and_names_the_file(self):
        r = self.r
        # README.md is one the run changed. Give both sides room, so git can merge them.
        self.git("fetch", "-q", "origin")
        lines = "".join(f"line {n}\n" for n in range(20))
        move_base(r, "lib.txt", lines)
        self.git("fetch", "-q", "origin")
        self.git("merge", "-q", "--no-edit", "origin/main")
        r.write("lib.txt", lines.replace("line 0\n", "mine\n"))
        r.commit("lib.txt")
        move_base(r, "lib.txt", lines.replace("line 19\n", "theirs\n"))
        out = self.done()[1]
        self.assertIn("stale base: origin/main moved 1 commit and changed files this run changed: lib.txt", out)
        self.assertNotIn("conflicts in", out)

    def test_a_conflict_fails_and_leaves_the_worktree_alone(self):
        move_base(self.r, "README.md")
        head = self.git("rev-parse", "HEAD")
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn("changed files this run changed: README.md", out)
        self.assertIn("stale base: merging origin/main conflicts in README.md", out)
        self.assertIn("catch up with `harness sync ABC-1`, never a rebase", out)
        self.assertNotIn("Base moved", out)
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain")), (head, ""))
        self.assertFalse((self.r.main / ".git" / "worktrees" / "ABC-1" / "MERGE_HEAD").exists())

    def test_a_conflict_in_a_file_the_run_did_not_change_is_the_owners(self):
        r = self.r
        lines = "".join(f"line {n}\n" for n in range(20))
        move_base(r, "lib.txt", lines)
        self.git("fetch", "-q", "origin")
        self.git("merge", "-q", "--no-edit", "origin/main")
        r.write("lib.txt", lines.replace("line 0", "mine"))
        r.commit("lib.txt")
        r.sh("git", "mv", "lib.txt", "moved name.txt")  # git reports the conflict under their new name
        move_base(r, "moved name.txt", lines.replace("line 0", "theirs"))
        out = self.done()[1]
        self.assertIn("conflicts in moved name.txt", out)
        self.assertIn("this run did not change moved name.txt, so the conflict is the owner's to settle", out)
        self.assertIn("`harness sync ABC-1` merges nothing and records the wait on the owner", out)

    def test_merging_the_base_by_hand_is_enough_to_catch_up(self):
        r = self.r
        old = self.git("rev-parse", "HEAD")
        move_base(r, "README.md")
        code, out = self.done()
        self.assertEqual(code, 1, out)
        # What 0.7.74 told a run to type. `done` names `harness sync` now, and a merge by hand still catches up.
        command = f'git -C "{r.root}" merge --no-edit origin/main'
        self.assertEqual(r.guard("Bash", {"command": command}, cwd=r.root), (0, ""))
        with self.assertRaises(AssertionError):  # the conflict `done` named
            self.git("merge", "--no-edit", "origin/main")
        r.write("README.md", "demo\nboth\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "--no-edit")
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn(f"PASS {self.GATE}", out)
        for redo in ("checks on final tree", "every item proven", "review covers HEAD, no open P1/P2"):
            self.assertIn(f"FAIL {redo}", out)
        head = self.git("rev-parse", "HEAD")
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, n=2, start=old))[0], 0)
        self.deliver(None)
        code, out = self.done()
        self.assertEqual(code, 0, out)

    def test_a_base_that_cannot_be_fetched_fails(self):
        self.r.origin.rename(self.r.origin.with_name("gone.git"))
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn(f"FAIL {self.GATE}", out)
        self.assertIn("cannot fetch origin/main", out)


class Hotfix(Port):
    def test_a_hotfix_and_its_forward_port_are_not_asked(self):
        self.hotfix()
        self.finish_the_hotfix()
        self.assertEqual(self.port()[0], 0)
        self.assertEqual(self.prove_port()[0], 0)
        self.assertEqual(self.port_pr()[0], 0)
        self.move_main("greet.py", "def greet():\n    return 'theirs'\n")
        code, out = self.done()
        self.assertEqual(code, 0, out)
        self.assertNotIn(Done.GATE, out)


class Verify(Claimed):
    def setUp(self):
        super().setUp()
        self.calls = self.plan.with_name("calls")
        self.claim()

    def test_a_stale_base_goes_back_to_the_run_before_anything_runs(self):
        move_base(self.r, "README.md")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("stale base: merging origin/main conflicts in README.md", out)
        self.assertIn("SENT BACK", out)
        for ran in ("typecheck", "PASS test", "A1 [unit]", "fresh review", "TESTS", "OVERSTATED"):
            self.assertNotIn(ran, out)
        found = self.record()
        self.assertEqual((found["result"], found["checks"], found["proofs"], found["reviews"], found["overstated"]),
                         ("fail", [], [], [], []))
        self.assertEqual(found["base_moved"], {"commits": 1, "overlap": ["README.md"], "conflicts": ["README.md"]})
        told = json.loads((self.r.run_dir / "reports" / "verification.json").read_text())
        self.assertIn("stale base", told["problems"][0])

    def test_it_counts_no_review_round_however_often_it_happens(self):
        move_base(self.r, "README.md")
        for _ in range(4):
            self.assertEqual(self.verify()[0], 1)
            self.assertEqual((self.state("status"), self.state("review_returns"), self.state("waiting")), ("work", "", ""))
            self.assertEqual(self.state("review_returned"), self.head())
            self.assertIn('"returned"', self.r.h("state", "ABC-1", "--json")[1])  # what Autopilot reads
            self.r.force_state(status="claimed-done")
        self.assertEqual(self.card()["review_rounds"], 1)

    def test_a_base_that_moved_elsewhere_is_recorded_and_the_note_is_not_asked(self):
        move_base(self.r, "other.txt")
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn("BASE moved 1 commit since the run left it, no overlap", out)
        self.assertEqual(self.record()["base_moved"], {"commits": 1, "overlap": [], "conflicts": []})
        self.assertEqual(self.state("status"), "delivered")

    def test_what_the_reviewers_said_about_this_head_is_kept(self):
        self.assertEqual(self.verify()[0], 0)
        before = self.record()
        self.assertTrue(before["reviews"])
        move_base(self.r, "README.md")
        self.assertEqual(self.verify()[0], 1)
        after = self.record()
        self.assertEqual((after["reviews"], after["spent"]), (before["reviews"], before["spent"]))

    def test_a_merged_pr_is_not_stale(self):
        self.r.sh("git", "fetch", "-q", "origin")
        self.r.sh("git", "merge", "-q", "--squash", self.head())
        self.r.sh("git", "commit", "-q", "-m", "squashed")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.gh(state="MERGED")
        out = self.verify()[1]
        self.assertNotIn("stale base", out)
        self.assertEqual(self.record()["base_moved"], {})

    def test_a_hotfix_branch_onto_the_base_is_asked(self):
        """The branch name alone does not get a PR past this: a run can push any name."""
        move_base(self.r, "README.md")
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD:refs/heads/hotfix/ABC-1")
        self.gh(headRefName="hotfix/ABC-1", head="hotfix/ABC-1")
        self.assertIn("stale base", self.verify()[1])

    def test_a_hotfix_onto_a_release_branch_is_not(self):
        with (self.r.main / ".harness" / "config.toml").open("a") as f:
            f.write('\n[release]\nbranch_template = "release/{major}.{minor}"\n')
        self.r.sh("git", "commit", "-q", "-am", "release branches")
        self.r.sh("git", "push", "-q", "origin", "main:refs/heads/release/1.4")
        move_base(self.r, "README.md")
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD:refs/heads/hotfix/ABC-1")
        self.gh(headRefName="hotfix/ABC-1", head="hotfix/ABC-1", baseRefName="release/1.4", base="release/1.4")
        self.assertNotIn("stale base", self.verify()[1])
        self.assertEqual(self.record()["base_moved"], {})
        self.assertTrue(self.record()["checks"])


if __name__ == "__main__":
    unittest.main()
