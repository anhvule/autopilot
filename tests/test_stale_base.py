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
