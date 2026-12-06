"""Warn when this plugin checkout is off main or behind the last-fetched origin/main.

Doctor prints the warning on every run. The guard prints it once per session and never
blocks. Neither path fetches. `check-version` fails when skills/, hooks/ or agents/
differ from origin/main but .claude-plugin/plugin.json's version does not.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

TREES = ("skills", "hooks", "agents")
REMOTE_REF = "origin/main"


def plugin_root() -> Path:
    override = os.environ.get("HARNESS_PLUGIN_ROOT", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[3]


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def _is_work_tree(root: Path) -> bool:
    if not root.is_dir():
        return False
    p = _git(root, "rev-parse", "--is-inside-work-tree")
    return p.returncode == 0 and p.stdout.strip() == "true"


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


def _fix_command(root: Path) -> str:
    quoted = shlex.quote(str(root))
    return f"git -C {quoted} checkout main && git -C {quoted} pull"


def plugin_warning(root: Path) -> str:
    """Detail after ``WARN plugin —``, or empty when there is nothing to warn about."""
    if not _is_work_tree(root):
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


def warn_once(session_id: str, root: Path | None = None) -> None:
    """Print the warning once for this session id. A repeat call prints nothing and never exits."""
    root = root or plugin_root()
    detail = plugin_warning(root)
    if not detail:
        return
    path = _session_marker(session_id, root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return
    except OSError:
        print(f"WARN plugin — {detail}", file=sys.stderr)
        return
    try:
        os.write(fd, b"1\n")
    finally:
        os.close(fd)
    print(f"WARN plugin — {detail}", file=sys.stderr)


def _version_of(text: str) -> str:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("version", ""))


def _changed_paths(root: Path) -> list[str]:
    names: list[str] = []
    diff = _git(root, "diff", "--name-only", REMOTE_REF, "--", *TREES)
    if diff.returncode == 0:
        names.extend(line for line in diff.stdout.splitlines() if line.strip())
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "--", *TREES)
    if untracked.returncode == 0:
        names.extend(line for line in untracked.stdout.splitlines() if line.strip())
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


def version_status(root: Path) -> tuple[str, str]:
    """``ok``, ``skip`` (no origin/main), or ``fail`` when the version did not move."""
    if not _has_ref(root):
        return "skip", "SKIP no origin/main ref"
    changed = _changed_paths(root)
    if not changed:
        return "ok", "VERSION OK"
    local_path = root / ".claude-plugin" / "plugin.json"
    local = _version_of(local_path.read_text()) if local_path.is_file() else ""
    shown = _git(root, "show", f"{REMOTE_REF}:.claude-plugin/plugin.json")
    origin = _version_of(shown.stdout) if shown.returncode == 0 else ""
    if local != origin:
        return "ok", "VERSION OK"
    listed = ", ".join(changed[:8])
    label = local or "(missing)"
    return "fail", (
        f"FAIL plugin.json version {label} is unchanged while "
        f"skills/, hooks/ or agents/ differ from origin/main: {listed}"
    )


def main(argv: list[str] | None = None) -> int:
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
