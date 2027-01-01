"""support.remembered: a set-up step runs once for the same files, and after that its result is copied."""
import os
import subprocess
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

    @remembered
    def makes_kind(self):
        self.r.write("kind.txt", self.kind + self.helper() + self.test_cmd, root=self.r.main)

    kind = "a"
    test_cmd = ""  # a setting, though its name starts as a test's does

    def helper(self):
        return ""

    def made_by(self, **own):
        """What the step makes for a class with these attributes of its own."""
        case = type("Other", (type(self),), own)()
        case.r = self.repo(contract="# five\n")
        case.makes_kind()
        text = (self.r.main / "kind.txt").read_text()
        self.r.close()
        return text

    def test_a_class_with_an_attribute_or_helper_of_its_own_gets_its_own_result(self):
        self.assertEqual(self.made_by(), "a")
        self.assertEqual(self.made_by(kind="b"), "b")
        self.assertEqual(self.made_by(helper=lambda self: "!"), "a!")
        self.assertEqual(self.made_by(test_cmd="?"), "a?")
        self.assertEqual(self.made_by(), "a")

    def test_an_attribute_that_cannot_be_compared_is_refused_and_a_number_or_none_is_compared(self):
        for value in (1.5, 2.5, None):
            self.repo(contract="# six\n")
            self.level = value
            self.step()
            self.r.close()
        self.assertEqual(len(self._ran), 3)
        self.repo(contract="# six\n")
        self.level = object()
        with self.assertRaisesRegex(AssertionError, "level"):
            self.step()

    def test_a_step_that_adds_to_a_list_of_the_test_is_refused(self):
        self.seen, self.repo(contract="# seven\n").env["MORE"] = [], "2"
        with self.assertRaisesRegex(AssertionError, "only files"):
            self.changes(lambda: self.seen.append("x"))

    def test_two_open_repos_never_share_a_folder(self):
        one, two = self.repo(), self.repo()
        self.assertNotEqual(one.main, two.main)
        one.close()
        one.close()  # closing twice gives the folder back once
        three, four = self.repo(), self.repo()
        self.assertEqual(len({two.main, three.main, four.main}), 3)

    def test_git_starts_no_work_of_its_own_behind_a_command(self):
        """After a commit, a fetch or a push, git tidies the repo in a process that outlives the command. Its lock file
        (`objects/maintenance.lock`) came and went while a repo was copied, and the copy failed."""
        r = self.repo()
        other = r.main.parent / "other"

        def traced(*cmd, cwd=None):
            p = subprocess.run(cmd, cwd=cwd or r.main, env={**r.env, "GIT_TRACE": "1"}, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stderr

        (r.main / "README.md").write_text("more\n")
        said = traced("git", "commit", "-q", "-a", "-m", "more")
        said += traced("git", "push", "-q", "origin", "main")  # the repo that receives it tidies too
        said += traced("git", "clone", "-q", str(r.origin), str(other))
        (other / "README.md").write_text("still more\n")
        said += traced("git", "commit", "-q", "-a", "-m", "still more", cwd=other)
        said += traced("git", "push", "-q", "origin", "main", cwd=other)
        said += traced("git", "pull", "-q", "origin", "main")
        self.assertIn("built-in: git commit", said)  # the trace is on
        self.assertNotIn("maintenance", said)
        self.assertNotIn("git gc", said)

    def test_a_remembered_copy_has_it_switched_off_too(self):
        for _ in range(2):  # made, then copied
            r = self.repo(contract="# eight\n")
            for repo in (r.origin, r.main):
                self.assertEqual(r.sh("git", "-C", str(repo), "config", "maintenance.auto"), "false")
            r.close()


if __name__ == "__main__":
    unittest.main()
