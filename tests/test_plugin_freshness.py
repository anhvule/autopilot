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

from support import GIT_ENV, GUARD, LAUNCH, PLUGIN, Repo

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

    def test_doctor_is_quiet_for_a_directory_inside_another_repo(self):
        root = init_plugin(Path(self.tmp.name), "enclosing")
        git(root, "checkout", "-q", "-b", "feature")
        nested = root / "vendor" / "plugin"
        nested.mkdir(parents=True)

        code, out = self.doctor(nested)

        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)
        self.assertNotIn("WARN plugin", out)

    def test_doctor_points_at_the_main_worktree_when_main_is_checked_out_elsewhere(self):
        root = init_plugin(Path(self.tmp.name), "wt")
        feature = Path(self.tmp.name) / "wt-feature"
        git(root, "worktree", "add", "-q", "-b", "feature", str(feature), "HEAD")
        commits_on_main(root, 2)
        set_fetch_age(feature, THREE_DAYS)

        code, out = self.doctor(feature)

        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)
        self.assertIn("WARN plugin", out)
        self.assertIn("branch feature", out)
        self.assertIn("2 commits behind origin/main", out)
        # git names a worktree by its real path; macOS temp dirs sit behind a symlink.
        self.assertIn(f"claude --plugin-dir {root.resolve()}", out)
        self.assertNotIn("checkout main", out)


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

    def guard(self, session: str, hook_event: str = "PreToolUse", path: Path | None = None):
        event = {
            "tool_name": "Read",
            "tool_input": {"file_path": str(path or (self.r.main / "README.md"))},
            "cwd": str(self.r.main),
            "session_id": session,
            "hook_event_name": hook_event,
        }
        env = {**self.r.env, "HARNESS_PLUGIN_ROOT": str(self.plugin), "HOME": str(self.home)}
        p = subprocess.run(
            [sys.executable, "-I", str(LAUNCH), str(GUARD)],
            input=json.dumps(event),
            env=env,
            capture_output=True,
            text=True,
        )
        return p.returncode, p.stdout, p.stderr

    def test_guard_warns_once_per_session_and_does_not_block(self):
        code, out, err = self.guard("sess-a")
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        text = payload["systemMessage"]
        self.assertIn("WARN plugin", text)
        self.assertIn("branch feature", text)
        self.assertIn("2 commits behind origin/main", text)
        self.assertIn("last fetched 3d ago", text)
        self.assertIn("checkout main", text)
        ctx = payload["hookSpecificOutput"]
        self.assertEqual(ctx["hookEventName"], "PreToolUse")
        self.assertEqual(ctx["additionalContext"], text)
        self.assertNotIn("permissionDecision", ctx)
        self.assertNotIn("WARN plugin", err)

        code, out, err = self.guard("sess-a")
        self.assertEqual(code, 0, err)
        self.assertNotIn("WARN plugin", out)
        self.assertNotIn("WARN plugin", err)

    def test_guard_warns_again_for_a_different_session(self):
        code, out, err = self.guard("sess-a", "PostToolUse")
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("WARN plugin", payload["systemMessage"])

        code, out, err = self.guard("sess-b")
        self.assertEqual(code, 0, err)
        self.assertIn("branch feature", json.loads(out)["systemMessage"])

    def test_guard_keeps_the_warning_on_stderr_when_it_blocks(self):
        secret = self.r.main / ".env"
        secret.write_text("TOKEN=1\n")
        code, out, err = self.guard("sess-block", path=secret)
        self.assertEqual(code, 2, err)
        self.assertIn("WARN plugin", err)
        self.assertIn("secret", err.lower())
        self.assertEqual(out.strip(), "")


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

    def test_a_finder_file_is_no_plugin_change_and_a_new_source_file_beside_it_is(self):
        root = init_plugin(Path(self.tmp.name), "finder")
        (root / ".gitignore").write_text((PLUGIN / ".gitignore").read_text())  # the rules this repo ships
        (root / "skills" / "build").mkdir()
        for folder in ("skills", "skills/build", "hooks", "agents"):
            (root / folder / ".DS_Store").write_bytes(b"\0\0\0\1Bud1")

        code, out = version_check(root)
        self.assertEqual(code, 0, out)
        self.assertIn("VERSION OK", out)

        (root / "skills" / "build" / "new.py").write_text("new\n")
        code, out = version_check(root)
        self.assertEqual(code, 1, out)
        self.assertIn("skills/build/new.py", out)
        self.assertNotIn(".DS_Store", out)

    def test_version_check_fails_when_a_stale_branch_edits_skills_without_a_bump(self):
        root = init_plugin(Path(self.tmp.name), "stale")
        git(root, "checkout", "-q", "-b", "feature")
        git(root, "checkout", "-q", "main")
        (root / "skills" / "SKILL.md").write_text("main changed\n")
        (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "0.7.1"}) + "\n")
        git(root, "commit", "-q", "-am", "bump on main")
        git(root, "push", "-q", "origin", "main")
        git(root, "checkout", "-q", "feature")
        (root / "skills" / "SKILL.md").write_text("feature changed\n")

        code, out = version_check(root)

        self.assertEqual(code, 1, out)
        self.assertIn("0.7.0", out)
        self.assertIn("skills/", out)

    def test_version_check_fails_when_the_tip_version_matches_origin_without_a_real_bump(self):
        root = init_plugin(Path(self.tmp.name), "same-tip")
        git(root, "checkout", "-q", "-b", "feature")
        git(root, "checkout", "-q", "main")
        (root / "skills" / "SKILL.md").write_text("main changed\n")
        (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "0.7.1"}) + "\n")
        git(root, "commit", "-q", "-am", "bump on main")
        git(root, "push", "-q", "origin", "main")
        git(root, "checkout", "-q", "feature")
        (root / "skills" / "SKILL.md").write_text("feature changed\n")
        (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": "0.7.1"}) + "\n")

        code, out = version_check(root)

        self.assertEqual(code, 1, out)
        self.assertIn("0.7.1", out)
        self.assertIn("skills/", out)

    def test_version_check_fails_when_the_directory_is_not_a_git_checkout(self):
        root = Path(self.tmp.name) / "not-a-repo"
        root.mkdir()

        code, out = version_check(root)

        self.assertEqual(code, 1, out)
        self.assertIn("FAIL", out)
        self.assertNotIn("SKIP", out)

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
