"""The guard's quick answer for a call it has nothing to check in: outside a harness repo, naming no secret.

`nothing_to_check` says True only when it is sure that the full guard would let the call through and say nothing.
Anything else is left to the full guard, so each test here may be wider than the rule it stands for, and never
narrower. This file loads no harness module: `tests/test_fast_path.py` lists what a call loads, and compares the
answers with the full guard's.
"""
from __future__ import annotations

import os

# The fixed part of every name in core.SECRET_GLOBS. A name that holds one may be a secret file.
SECRET_HINTS = (".env", ".dev.vars", ".pem", ".key", ".p12", ".pfx", ".keystore", ".jks", "id_rsa", "id_ed25519",
                ".secrets", "secrets.")
PATH_TOOLS = ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep", "Glob")
PATH_KEYS = ("file_path", "notebook_path", "path", "glob")
TOWER_MARKER = ".tower-session"  # markers.TOWER_SESSION_MARKER
CONFIG = os.path.join(".harness", "config.toml")


def nothing_to_check(raw: bytes) -> bool:
    import json
    event = json.loads(raw.decode("utf-8"))
    tool, inp, cwd = event["tool_name"], event.get("tool_input") or {}, event.get("cwd") or "."
    if not (isinstance(tool, str) and tool and isinstance(inp, dict) and isinstance(cwd, str)):
        return False
    if os.environ.get("HARNESS_TOWER") or os.path.exists(os.path.join(cwd, TOWER_MARKER)):
        return False
    return (not _may_be_harness_repo(cwd) and not _may_name_secret(tool, inp, cwd)
            and _plugin_checked(event.get("session_id")))


def _hinted(text: str) -> bool:
    return any(hint in text for hint in SECRET_HINTS)


def _may_name_secret(tool: str, inp: dict, cwd: str) -> bool:
    if tool == "Bash":
        cmd = inp.get("command", "")
        # Quotes and backslashes split a name the shell puts together again. `$'…'` can spell one in escapes.
        joined = cmd.replace("\\\n", "").translate({ord(c): None for c in "'\"\\"})
        return "$'" in cmd or _hinted(cmd) or _hinted(joined)
    if tool not in PATH_TOOLS:
        return False
    given = [inp[key] for key in PATH_KEYS if inp.get(key)]
    if any(not isinstance(value, str) or _hinted(value) for value in given):
        return True
    return tool == "Grep" and _folder_may_hold_secret(os.path.join(cwd, inp.get("path") or ""))


def _folder_may_hold_secret(folder: str) -> bool:
    """A Grep of a folder reads the files in it, so their names count. Takes one `git`."""
    if not os.path.isdir(folder):
        return False
    import subprocess
    listed = subprocess.run(["git", "ls-files", "-z", "-c", "-o", "--exclude-standard"],
                            cwd=folder, capture_output=True, timeout=2)
    return listed.returncode != 0 or _hinted(listed.stdout.decode("utf-8", "surrogateescape"))


def _may_be_harness_repo(cwd: str) -> bool:
    """True unless no folder git could call the main checkout of `cwd` holds harness files.

    Reads the folders instead of asking git. Every folder above `cwd` counts, not only the nearest repo.
    """
    if any(name.startswith("GIT_") and name.endswith("DIR") for name in os.environ):
        return True  # git may look somewhere else entirely
    folder = os.path.realpath(cwd)
    while True:
        if _has_harness_files(folder) or _has_harness_files(_main_checkout(os.path.join(folder, ".git"))):
            return True
        above = os.path.dirname(folder)
        if above == folder:
            return False
        folder = above


def _main_checkout(git: str) -> str:
    """The folder that holds the shared git folder `git` leads to. A worktree and a submodule have a file there."""
    if os.path.isfile(git):
        git = os.path.join(os.path.dirname(git), _line(git).partition("gitdir:")[2].strip())
    elif not os.path.isdir(git):
        return ""
    shared = os.path.join(git, "commondir")
    if os.path.isfile(shared):
        git = os.path.join(git, _line(shared))
    return os.path.dirname(os.path.realpath(git))


def _line(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read(8192).strip()


def _has_harness_files(folder: str) -> bool:
    if not folder:
        return False
    if os.path.lexists(os.path.join(folder, CONFIG)):
        return True
    task = os.path.join(folder, "task")
    return os.path.isdir(task) and any(os.path.lexists(os.path.join(task, key, "state.yaml")) for key in os.listdir(task))


def _plugin_checked(session_id) -> bool:
    """True when this session already had its stale-plugin check. Same marker as plugin_freshness."""
    if not session_id:
        return False
    import hashlib
    root = os.environ.get("HARNESS_PLUGIN_ROOT", "").strip() or os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    root = os.path.realpath(os.path.expanduser(root))
    digest = hashlib.sha256(f"{session_id}\n{root}".encode()).hexdigest()[:32]
    return os.path.exists(os.path.join(os.path.expanduser("~"), ".harness", "plugin-freshness", digest))
