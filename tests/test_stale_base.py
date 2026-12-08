"""pr lifecycle 04: `done` refuses a Stale base."""
import json
import unittest

from test_harness import LifecycleBase


class Moved(LifecycleBase):
    def delivered(self):
        head = self.start()
        self.r.h("lane", "ABC-1")
        self.deliver(head)

    def move_base(self, rel, text="theirs\n"):
        r = self.r
        (r.main / rel).write_text(text)
        r.sh("git", "add", rel)
        r.sh("git", "commit", "-q", "-m", f"theirs {rel}")
        r.sh("git", "push", "-q", "origin", "main")

    def done(self):
        return self.r.h("done", "ABC-1")

    def notes(self, line):
        state = json.loads(self.r.gh_state.read_text())
        state["body"] = state["body"].replace("## Notes\n", f"## Notes\n{line}\n")
        self.r.gh_state.write_text(json.dumps(state))


class StaleBase(Moved):
    def test_a_base_that_did_not_move_needs_no_note(self):
        self.delivered()
        code, out = self.done()
        self.assertEqual(code, 0, out)

    def test_a_base_that_moved_elsewhere_passes_with_the_note(self):
        self.delivered()
        self.move_base("other.txt")
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn("Base moved 1 commits, no overlap", out)
        self.notes("Base moved 2 commits, no overlap")
        self.assertEqual(self.done()[0], 1)
        self.notes("Base moved 1 commits, no overlap")
        code, out = self.done()
        self.assertEqual(code, 0, out)

    def test_overlap_and_conflict_fail_and_leave_the_worktree_alone(self):
        self.delivered()
        self.move_base("README.md", "theirs\n")
        head = self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD")
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn("changed files this run changed: README.md", out)
        self.assertIn("conflicts in README.md", out)
        self.assertEqual(self.r.sh("git", "-C", str(self.r.root), "status", "--porcelain"), "")
        self.assertEqual(self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD"), head)


if __name__ == "__main__":
    unittest.main()


class Sync(Moved):
    def git(self, *args):
        return self.r.sh("git", "-C", str(self.r.root), *args)

    def sync(self):
        return self.r.h("sync", "ABC-1")

    def test_a_clean_merge_makes_the_earlier_work_stale(self):
        self.delivered()
        self.move_base("README2.md")
        old = self.git("rev-parse", "HEAD")
        code, out = self.sync()
        self.assertEqual(code, 0, out)
        head = self.git("rev-parse", "HEAD")
        self.assertEqual(self.git("rev-parse", "HEAD^1"), old)  # a merge, not a rebase
        base = self.r.sh("git", "rev-parse", "origin/main")
        self.assertEqual(self.git("rev-parse", "HEAD^2"), base)
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "base_sha")[1].strip(), base)
        code, out = self.done()
        self.assertEqual(code, 1, out)
        for stale in ("checks ran on", "no proof on build", "no code review covers HEAD"):
            self.assertIn(stale, out)
        self.deliver(head)  # a review of the merge delta, new checks and proofs
        code, out = self.done()
        self.assertEqual(code, 0, out)

    def test_a_conflict_in_the_runs_own_file_is_left_to_resolve(self):
        self.delivered()
        self.move_base("README.md")
        code, out = self.sync()
        self.assertEqual(code, 1, out)
        self.assertIn("README.md", out)
        self.assertTrue(self.git("rev-parse", "MERGE_HEAD"))
        self.r.write("README.md", "demo\nboth\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "--no-edit")
        self.done()
        base = self.r.sh("git", "rev-parse", "origin/main")
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "base_sha")[1].strip(), base)

    def test_a_conflict_elsewhere_aborts_and_waits_on_the_owner(self):
        # The base renames a file the run edited, so git reports the conflict under their new name,
        # which is not a file this run changed.
        r = self.r
        lines = "".join(f"line {n}\n" for n in range(20))
        (r.main / "lib.txt").write_text(lines)
        r.sh("git", "add", "lib.txt")
        r.sh("git", "commit", "-q", "-m", "lib")
        r.sh("git", "push", "-q", "origin", "main")
        self.delivered()
        r.write("lib.txt", lines.replace("line 0", "mine"))
        r.commit("lib.txt")
        r.sh("git", "mv", "lib.txt", "moved.txt")
        self.move_base("moved.txt", lines.replace("line 0", "theirs"))
        old = self.git("rev-parse", "HEAD")
        code, out = self.sync()
        self.assertEqual(code, 3, out)
        self.assertIn("base conflict in moved.txt", out)
        self.assertEqual(self.git("rev-parse", "HEAD"), old)
        self.assertEqual(self.git("status", "--porcelain"), "")
        state = r.h("state", "ABC-1")[1]
        self.assertIn("waiting: owner", state)
        self.assertIn("waiting_reason: base conflict in moved.txt", state)

    def test_a_hotfix_is_refused(self):
        self.delivered()
        self.r.h("state", "ABC-1", "--set", "base_kind=hotfix")
        code, out = self.sync()
        self.assertEqual(code, 2, out)


if __name__ == "__main__":
    unittest.main()
