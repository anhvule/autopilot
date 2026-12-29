"""support.remembered: a set-up step runs once for the same files, and after that its result is copied."""
import os
import unittest
from pathlib import Path

from support import Repo, remembered


class Steps(unittest.TestCase):
    """`_ran` counts how often the step really ran; a name with `_` is not compared."""

    def setUp(self):
        self._ran = []

    def repo(self, **kwargs):
        self.r = Repo(**kwargs)
        self.addCleanup(self.r.close)
        return self.r

    @remembered
    def step(self, text="made"):
        self._ran.append(text)
        self.r.write("made/by.txt", text, root=self.r.main)
        (self.r.main / "link").symlink_to("made")
        (self.r.main / "README.md").unlink()
        self.r.sh("git", "add", "-A")
        self.r.sh("git", "commit", "-q", "-m", text)
        return self.r.sh("git", "rev-parse", "HEAD")

    def tree(self):
        base = Path(self.r.tmp.name)
        return {str(p.relative_to(base)): (p.lstat().st_mode, os.readlink(p) if p.is_symlink() else
                                           p.read_bytes() if p.is_file() else None) for p in base.rglob("*")}

    def test_the_second_time_the_result_is_copied_and_is_the_same(self):
        self.repo(contract="# one\n")
        made, tree = self.step(), self.tree()
        self.r.close()
        self.repo(contract="# one\n")
        self.assertTrue((self.r.main / "README.md").exists())
        self.assertEqual(self.step(), made)
        self.assertEqual(self._ran, ["made"])
        self.assertEqual(self.tree(), tree)
        self.assertEqual(self.r.sh("git", "status", "--porcelain"), "")
        self.assertEqual(self.r.sh("git", "rev-parse", "HEAD"), made)
        self.r.sh("git", "push", "-q", "origin", "main")

    def test_what_a_test_does_to_its_copy_reaches_no_other_test(self):
        for _ in range(3):
            self.repo(contract="# two\n")
            self.step()
            self.assertEqual((self.r.main / "made" / "by.txt").read_text(), "made")
            self.assertFalse((self.r.main / "left.txt").exists())
            (self.r.main / "made" / "by.txt").write_text("changed")
            (self.r.main / "left.txt").write_text("left")
            self.r.close()
        self.assertEqual(self._ran, ["made"])

    def test_another_file_mode_variable_or_argument_runs_it_again(self):
        def changed(change, *args):
            self.repo(contract="# three\n")
            change()
            self.step(*args)
            self.r.close()
            return len(self._ran)

        readme = lambda: self.r.main / "README.md"  # noqa: E731
        self.assertEqual(changed(lambda: None), 1)
        self.assertEqual(changed(lambda: readme().write_text("Demo\n")), 2)
        self.assertEqual(changed(lambda: readme().chmod(0o755)), 3)
        self.assertEqual(changed(lambda: (self.r.main / "empty").mkdir()), 4)
        self.assertEqual(changed(lambda: self.r.env.update(MORE="1")), 5)
        self.assertEqual(changed(lambda: None, "other"), 6)
        self.assertEqual(changed(lambda: None), 6)

    def test_a_step_that_fails_is_not_kept(self):
        for _ in range(2):
            self.repo(contract="# four\n")
            with self.assertRaises(AssertionError):
                self.fails()
            self.r.close()
        self.assertEqual(self._ran, ["fails", "fails"])

    @remembered
    def fails(self):
        self._ran.append("fails")
        self.fail("no")

    def test_a_step_that_changes_more_than_files_is_refused(self):
        """A copy would not bring that back, so the second test would get less than the first."""
        for more in (lambda: setattr(self, "head", "x"), lambda: self.r.env.update(MORE="1"),
                     lambda: self.addCleanup(print)):
            self.repo()
            with self.assertRaisesRegex(AssertionError, "only files"):
                self.changes(more)
            self.r.close()

    @remembered
    def changes(self, more):
        more()

    def test_two_open_repos_never_share_a_folder(self):
        one, two = self.repo(), self.repo()
        self.assertNotEqual(one.main, two.main)
        one.close()
        one.close()  # closing twice gives the folder back once
        three, four = self.repo(), self.repo()
        self.assertEqual(len({two.main, three.main, four.main}), 3)


if __name__ == "__main__":
    unittest.main()
