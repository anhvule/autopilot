"""Warn when this plugin checkout is off main or behind the last-fetched origin/main.

Doctor prints the warning on every run. The guard prints it once per session and never
blocks. Neither path fetches. `check-version` fails when skills/, hooks/ or agents/
differ from origin/main but .claude-plugin/plugin.json's version does not.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

import core

TREES = ("skills", "hooks", "agents")
REMOTE_REF = "origin/main"


def plugin_root() -> Path:
    override = os.environ.get("HARNESS_PLUGIN_ROOT", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[3]


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return core.git_run(root, *args, timeout=2)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "git timed out")


def _is_plugin_checkout(root: Path) -> bool:
    """True only when `root` itself is the worktree, not a directory inside one."""
    if not root.is_dir():
        return False
    p = _git(root, "rev-parse", "--show-toplevel")
    if p.returncode != 0:
        return False
    return Path(p.stdout.strip()).resolve() == root.resolve()


def _branch(root: Path) -> str:
    p = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if p.returncode != 0:
        return "HEAD"
    return p.stdout.strip() or "HEAD"


def _has_ref(root: Path, ref: str = REMOTE_REF) -> bool:
    return _git(root, "rev-parse", "--verify", "--quiet", ref).returncode == 0


def _behind(root: Path, ref: str = REMOTE_REF) -> int | None:
    p = _git(root, "rev-list", "--count", f"HEAD..{ref}")
    if p.returncode != 0:
        return None
    try:
        return int(p.stdout.strip())
    except ValueError:
        return None


def _fetch_age_seconds(root: Path, ref: str = REMOTE_REF) -> int | None:
    """Age of the last local update of the remote-tracking ref. Does not fetch."""
    p = _git(root, "rev-parse", "--path-format=absolute", "--git-path", f"logs/refs/remotes/{ref}")
    if p.returncode != 0:
        return None
    path = Path(p.stdout.strip())
    if not path.is_file():
        return None
    last = ""
    for line in path.read_text(errors="replace").splitlines():
        if line.strip():
            last = line
    match = None
    for match in re.finditer(r"(\d+)\s+[+-]\d{4}\t", last):
        pass
    if match is None:
        return None
    return max(0, int(time.time()) - int(match.group(1)))


def _age_phrase(seconds: int | None) -> str:
    if seconds is None:
        return "unknown"
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def _main_worktree(root: Path) -> Path | None:
    """The worktree that has `main` checked out, if there is one."""
    p = _git(root, "worktree", "list", "--porcelain")
    if p.returncode != 0:
        return None
    current: Path | None = None
    for line in p.stdout.splitlines():
        if line.startswith("worktree "):
            current = Path(line.split(" ", 1)[1])
        elif line == "branch refs/heads/main" and current is not None:
            return current
    return None


def _fix_command(root: Path) -> str:
    main_tree = _main_worktree(root)
    if main_tree is not None and main_tree.resolve() != root.resolve():
        return f"claude --plugin-dir {shlex.quote(str(main_tree))}"
    quoted = shlex.quote(str(root))
    if _branch(root) == "main":
        return f"git -C {quoted} pull"
    return f"git -C {quoted} checkout main && git -C {quoted} pull"


def plugin_warning(root: Path) -> str:
    """Detail after ``WARN plugin —``, or empty when there is nothing to warn about."""
    if not _is_plugin_checkout(root):
        return ""
    branch = _branch(root)
    off_main = branch != "main"
    if not _has_ref(root):
        if not off_main:
            return ""
        return f"branch {branch} is not main; origin/main has not been fetched. Fix: {_fix_command(root)}"
    behind = _behind(root)
    if behind is None:
        if not off_main:
            return ""
        return f"branch {branch} is not main; origin/main has not been fetched. Fix: {_fix_command(root)}"
    if not off_main and behind == 0:
        return ""
    noun = "commit" if behind == 1 else "commits"
    age = _age_phrase(_fetch_age_seconds(root))
    return (
        f"branch {branch} is {behind} {noun} behind origin/main; "
        f"last fetched {age}. Fix: {_fix_command(root)}"
    )


def _session_marker(session_id: str, root: Path) -> Path:
    digest = hashlib.sha256(f"{session_id}\n{root}".encode()).hexdigest()[:32]
    return Path.home() / ".harness" / "plugin-freshness" / digest


def session_warning(session_id: str, root: Path | None = None) -> str:
    """The warning line once per session id, or empty. Does not print and does not exit.

    An empty session id is not a session, so the line is returned on every call.
    The check runs once per session, whatever it finds: the marker is read before git runs, and claimed
    when there is nothing to say too. `hooks/fast_path.py` reads the same marker.
    """
    root = (root or plugin_root()).resolve()
    marker = _session_marker(session_id, root) if session_id else None
    if marker is not None and marker.exists():
        return ""
    detail = plugin_warning(root)
    line = f"WARN plugin — {detail}" if detail else ""
    if marker is None:
        return line
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return ""
    except OSError:
        return line
    try:
        os.write(fd, b"1\n")
    finally:
        os.close(fd)
    return line


def _version_of(text: str) -> str:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("version", ""))


def _ref_state(root: Path, ref: str) -> tuple[str, str]:
    """``ok`` plus the sha, ``missing`` when the ref is absent, or ``error`` plus git's message."""
    p = _git(root, "rev-parse", "--verify", "--quiet", ref)
    if p.returncode == 0:
        return "ok", p.stdout.strip()
    if p.returncode == 1 and not (p.stderr or "").strip():
        return "missing", ""
    return "error", (p.stderr or p.stdout).strip() or f"git rev-parse {ref} failed"


def _changed_paths(root: Path, rev: str) -> tuple[str, list[str]]:
    diff = _git(root, "diff", "--name-only", rev, "--", *TREES)
    if diff.returncode != 0:
        return "error", [(diff.stderr or diff.stdout).strip() or "git diff failed"]
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "--", *TREES)
    if untracked.returncode != 0:
        return "error", [(untracked.stderr or untracked.stdout).strip() or "git ls-files failed"]
    names: list[str] = []
    names.extend(line for line in diff.stdout.splitlines() if line.strip())
    names.extend(line for line in untracked.stdout.splitlines() if line.strip())
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        if name not in seen:
            seen.add(name)
            out.append(name)
    return "ok", out


def _version_at(root: Path, rev: str) -> str:
    shown = _git(root, "show", f"{rev}:.claude-plugin/plugin.json")
    if shown.returncode != 0:
        return ""
    return _version_of(shown.stdout)


def version_status(root: Path) -> tuple[str, str]:
    """``ok``, ``skip`` (no origin/main), or ``fail`` when this change did not bump the version.

    The trees are compared with ``origin/main`` and, when it differs, with the merge-base of
    ``HEAD`` and ``origin/main``. A version string that differs from ``origin/main`` only because
    this checkout is behind does not count as a bump.
    """
    state, origin_sha = _ref_state(root, REMOTE_REF)
    if state == "missing":
        return "skip", "SKIP no origin/main ref"
    if state == "error":
        return "fail", f"FAIL {origin_sha}"
    local_path = root / ".claude-plugin" / "plugin.json"
    local = _version_of(local_path.read_text()) if local_path.is_file() else ""
    revs = [REMOTE_REF]
    base = _git(root, "merge-base", "HEAD", REMOTE_REF)
    base_sha = base.stdout.strip() if base.returncode == 0 else ""
    if base_sha and base_sha != origin_sha:
        revs.append(base_sha)
    label_for = {REMOTE_REF: REMOTE_REF, base_sha: "its merge-base with origin/main"}
    for rev in revs:
        status, changed = _changed_paths(root, rev)
        if status == "error":
            return "fail", f"FAIL {changed[0]}"
        if changed and local == _version_at(root, rev):
            listed = ", ".join(changed[:8])
            label = local or "(missing)"
            where = label_for.get(rev, rev)
            return "fail", (
                f"FAIL plugin.json version {label} is unchanged while "
                f"skills/, hooks/ or agents/ differ from {where}: {listed}"
            )
    return "ok", "VERSION OK"


def main(argv: list[str] | None = None) -> int:
    import argparse  # here only: the guard loads this module on every call

    parser = argparse.ArgumentParser(description="Require a plugin.json version bump when the plugin trees change.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("check-version", help="compare skills/, hooks/ and agents/ with origin/main")
    check.add_argument("--root", type=Path, default=None)
    args = parser.parse_args(argv)
    root = Path(args.root).expanduser().resolve() if args.root else plugin_root()
    status, message = version_status(root)
    print(message)
    return 1 if status == "fail" else 0


if __name__ == "__main__":
    raise SystemExit(main())
