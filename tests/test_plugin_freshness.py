"""Stale plugin warning, install path, and version bump (JAC-6 gap closure ticket 02)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from support import GIT_ENV, PLUGIN, Repo

CHECK = PLUGIN / "skills" / "build" / "scripts" / "plugin_freshness.py"
README = PLUGIN / "README.md"
GIT = {**os.environ, **GIT_ENV}
THREE_DAYS = 3 * 86400 + 100


def git(cwd: Path, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(cwd), *args], env=GIT, capture_output=True, text=True)
    if p.returncode:
        raise AssertionError(f"git {' '.join(args)} failed: {p.stderr}")
    return p.stdout.strip()


def init_plugin(tmp: Path, name: str = "plugin") -> Path:
    """A plugin checkout whose origin/main matches the committed tree."""
    origin = tmp / f"{name}.git"
    root = tmp / name
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], env=GIT, check=True, capture_output=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(root)], env=GIT, check=True, capture_output=True)
    (root / "README.md").write_text("plugin\n")
    (root / ".claude-plugin").mkdir()
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "0.7.0"}) + "\n")
    (root / "skills").mkdir()
    (root / "skills" / "SKILL.md").write_text("skill\n")
    (root / "hooks").mkdir()
    (root / "hooks" / "guard.py").write_text("# hook\n")
    (root / "agents").mkdir()
    (root / "agents" / "reviewer.md").write_text("agent\n")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    git(root, "push", "-q", "origin", "main")
    return root


def commits_on_main(root: Path, n: int) -> None:
    git(root, "checkout", "-q", "main")
    for i in range(n):
        (root / "README.md").write_text(f"plugin {i}\n")
        git(root, "commit", "-q", "-am", f"main {i}")
    git(root, "push", "-q", "origin", "main")


def reflog(root: Path) -> Path:
    out = git(root, "rev-parse", "--path-format=absolute", "--git-path", "logs/refs/remotes/origin/main")
    return Path(out)


def set_fetch_age(root: Path, seconds_ago: int) -> None:
    path = reflog(root)
    lines = path.read_text().splitlines()
    ts = int(time.time()) - seconds_ago
    lines[-1] = re.sub(r"\d+(?=\s[+-]\d{4}\t)", str(ts), lines[-1], count=1)
    path.write_text("\n".join(lines) + "\n")


def version_check(root: Path) -> tuple[int, str]:
    p = subprocess.run(
        [sys.executable, str(CHECK), "check-version", "--root", str(root)],
        env=GIT, capture_output=True, text=True,
    )
    return p.returncode, p.stdout + p.stderr


class DoctorPluginFreshness(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        code, out = self.r.h("bootstrap", "--policy", "solo")
        self.assertEqual(code, 0, out)

    def doctor(self, plugin: Path) -> tuple[int, str]:
        self.r.env["HARNESS_PLUGIN_ROOT"] = str(plugin)
        return self.r.h("doctor")

    def test_doctor_warns_when_a_feature_branch_is_behind_main(self):
        root = init_plugin(Path(self.tmp.name))
        git(root, "checkout", "-q", "-b", "feature")
        commits_on_main(root, 2)
        git(root, "checkout", "-q", "feature")
        set_fetch_age(root, THREE_DAYS)
        before = reflog(root).read_text()

        code, out = self.doctor(root)

        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)
        self.assertIn("WARN plugin", out)
        self.assertIn("branch feature", out)
        self.assertIn("2 commits behind origin/main", out)
        self.assertIn("last fetched 3d ago", out)
        self.assertIn("checkout main", out)
        self.assertIn("pull", out)
        self.assertNotRegex(out, r"(?m)^FAIL plugin")
        self.assertEqual(reflog(root).read_text(), before)

    def test_doctor_warns_when_main_itself_is_behind(self):
        root = init_plugin(Path(self.tmp.name), "behind")
        commits_on_main(root, 2)
        git(root, "reset", "--hard", "HEAD~2")
        set_fetch_age(root, THREE_DAYS)

        code, out = self.doctor(root)

        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)
        self.assertIn("WARN plugin", out)
        self.assertIn("branch main", out)
        self.assertIn("2 commits behind origin/main", out)
        self.assertIn("last fetched 3d ago", out)

    def test_doctor_warns_on_a_feature_branch_that_is_level_with_main(self):
        root = init_plugin(Path(self.tmp.name), "level")
        git(root, "checkout", "-q", "-b", "feature")
        set_fetch_age(root, THREE_DAYS)

        code, out = self.doctor(root)

        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)
        self.assertIn("WARN plugin", out)
        self.assertIn("branch feature", out)
        self.assertIn("0 commits behind origin/main", out)

    def test_doctor_is_quiet_when_main_is_up_to_date(self):
        root = init_plugin(Path(self.tmp.name), "current")
        set_fetch_age(root, THREE_DAYS)
        before = reflog(root).read_text()

        code, out = self.doctor(root)

        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)
        self.assertNotIn("WARN plugin", out)
        self.assertEqual(reflog(root).read_text(), before)

    def test_doctor_is_quiet_for_an_install_directory(self):
        install = Path(self.tmp.name) / "install"
        install.mkdir()

        code, out = self.doctor(install)

        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)
        self.assertNotIn("WARN plugin", out)


class GuardPluginFreshness(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.plugin = init_plugin(Path(self.tmp.name))
        git(self.plugin, "checkout", "-q", "-b", "feature")
        commits_on_main(self.plugin, 2)
        git(self.plugin, "checkout", "-q", "feature")
        set_fetch_age(self.plugin, THREE_DAYS)

    def guard(self, session: str):
        env = {
            "HARNESS_PLUGIN_ROOT": str(self.plugin),
            "HOME": str(self.home),
        }
        return self.r.guard(
            "Read",
            {"file_path": str(self.r.main / "README.md")},
            env=env,
            event_extra={"session_id": session},
        )

    def test_guard_warns_once_per_session_and_does_not_block(self):
        code, err = self.guard("sess-a")
        self.assertEqual(code, 0, err)
        self.assertIn("WARN plugin", err)
        self.assertIn("branch feature", err)
        self.assertIn("2 commits behind origin/main", err)
        self.assertIn("last fetched 3d ago", err)
        self.assertIn("checkout main", err)

        code, err = self.guard("sess-a")
        self.assertEqual(code, 0, err)
        self.assertNotIn("WARN plugin", err)

    def test_guard_warns_again_for_a_different_session(self):
        code, err = self.guard("sess-a")
        self.assertEqual(code, 0, err)
        self.assertIn("WARN plugin", err)

        code, err = self.guard("sess-b")
        self.assertEqual(code, 0, err)
        self.assertIn("WARN plugin", err)
        self.assertIn("branch feature", err)


class InstallPathDocs(unittest.TestCase):
    def test_readme_documents_the_install_path(self):
        text = README.read_text()
        self.assertIn("## Install path", text)
        self.assertIn("main worktree", text)
        self.assertIn("install directory", text)
        self.assertIn("never the dev checkout", text)


class VersionBump(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_version_check_fails_when_skills_change_and_the_version_does_not(self):
        root = init_plugin(Path(self.tmp.name))
        (root / "skills" / "SKILL.md").write_text("changed\n")

        code, out = version_check(root)

        self.assertEqual(code, 1, out)
        self.assertIn("0.7.0", out)
        self.assertIn("skills/", out)

    def test_version_check_fails_when_hooks_or_agents_change_without_a_bump(self):
        for tree, rel in (("hooks", "hooks/guard.py"), ("agents", "agents/reviewer.md")):
            with self.subTest(tree=tree):
                root = init_plugin(Path(self.tmp.name), tree)
                (root / rel).write_text("changed\n")
                code, out = version_check(root)
                self.assertEqual(code, 1, out)
                self.assertIn(f"{tree}/", out)

    def test_version_check_fails_when_an_untracked_skill_is_added(self):
        root = init_plugin(Path(self.tmp.name), "untracked")
        (root / "skills" / "new.md").write_text("new\n")

        code, out = version_check(root)

        self.assertEqual(code, 1, out)
        self.assertIn("skills/new.md", out)

    def test_version_check_passes_after_the_version_bumps(self):
        root = init_plugin(Path(self.tmp.name), "bumped")
        (root / "skills" / "SKILL.md").write_text("changed\n")
        (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "0.7.1"}) + "\n")

        code, out = version_check(root)

        self.assertEqual(code, 0, out)
        self.assertIn("VERSION OK", out)

    def test_version_check_passes_when_those_trees_do_not_differ(self):
        root = init_plugin(Path(self.tmp.name), "same")

        code, out = version_check(root)

        self.assertEqual(code, 0, out)
        self.assertIn("VERSION OK", out)

    def test_version_check_skips_when_origin_main_is_absent(self):
        root = Path(self.tmp.name) / "noref"
        root.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main", str(root)], env=GIT, check=True)
        (root / "skills").mkdir()
        (root / "skills" / "SKILL.md").write_text("skill\n")
        git(root, "add", ".")
        git(root, "commit", "-q", "-m", "init")

        code, out = version_check(root)

        self.assertEqual(code, 0, out)
        self.assertIn("SKIP", out)
        self.assertIn("origin/main", out)

    def test_this_checkout_bumps_the_version_when_plugin_trees_differ(self):
        code, out = version_check(PLUGIN)
        if out.startswith("SKIP") and "origin/main" in out:
            self.skipTest(out.strip())
        self.assertEqual(code, 0, out)
        self.assertIn("VERSION OK", out)


if __name__ == "__main__":
    unittest.main()
