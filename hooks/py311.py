#!/usr/bin/env python3
"""Find a Python 3.11+ interpreter. Must stay runnable on Python 3.9.

hooks/launch.py and the entry scripts share this finder (ADR 0004). A cache hit loads
neither `shutil` nor `subprocess`: on an old `python3` it is on the way of every hook.
"""
from __future__ import annotations

import os
import sys

MIN = (3, 11)
NAMES = ("python3.13", "python3.12", "python3.11")
# Set on the re-exec'd process so an interpreter that still reports < 3.11 cannot loop.
GUARD = "HARNESS_PY311_REEXEC"
INSTALL_MSG = (
    "Python 3.11+ not found (looked for python3.13, python3.12, python3.11, "
    "python3, then uv); install python3.11+ or uv"
)


def which(name):
    """The program PATH gives for name, or None. `shutil.which` without its imports, or the current folder."""
    for folder in os.environ.get("PATH", os.defpath).split(os.pathsep):
        path = os.path.join(folder, name)
        if folder and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def cache_file():
    return os.path.join(os.environ.get("HARNESS_HOME") or os.path.expanduser("~/.harness"), "interpreter")


def _entry(path):
    """What the cache holds for path, or None when it may not be cached.

    Only an interpreter PATH gives right now under one of the names below counts. The file can be
    edited by anyone who can run a command, so it never adds a program that was not already in reach.
    """
    if not os.path.isabs(path) or path not in [which(name) for name in NAMES + ("python3",)]:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    return "%s\n%d %d %d\n" % (path, st.st_mtime_ns, st.st_size, st.st_ino)


def cached():
    """The interpreter an earlier lookup found, while its file and PATH are as they were. Else None."""
    try:
        with open(cache_file(), encoding="utf-8") as f:
            held = f.read(8192)
        path = held.split("\n", 1)[0]
        return path if held == _entry(path) else None
    except (OSError, ValueError):
        return None


def remember(path):
    """Keep what the full lookup found. A cache that cannot be written only costs time."""
    entry = _entry(path)
    if entry is None:
        return
    target = cache_file()
    part = "%s.%d" % (target, os.getpid())
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(part, "w", encoding="utf-8") as f:
            f.write(entry)
        os.replace(part, target)
    except (OSError, ValueError):
        pass


def version_of(exe):
    """Return (major, minor) for exe, or None if it cannot be probed."""
    import subprocess
    try:
        out = subprocess.check_output(
            [exe, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
        )
        parts = out.strip().split(".")
        return int(parts[0]), int(parts[1])
    except (OSError, subprocess.CalledProcessError, ValueError, IndexError):
        return None


def resolve():
    """Pick the first Python 3.11+ the hooks and entry scripts should use, or None."""
    import subprocess
    for name in NAMES:
        path = which(name)
        if path:
            ver = version_of(path)
            if ver and ver >= MIN:
                return path
    path = which("python3")
    if path:
        ver = version_of(path)
        if ver and ver >= MIN:
            return path
    uv = which("uv")
    if uv:
        try:
            out = subprocess.check_output(
                [uv, "python", "find", ">=3.11"],
                stderr=subprocess.DEVNULL,
                universal_newlines=True,
            )
            found = out.strip()
            if found and os.path.isfile(found):
                return found
        except (OSError, subprocess.CalledProcessError):
            pass
    return None


def reexec():
    """Replace this process with Python 3.11+ when the running one is older.

    Returns when this interpreter is already new enough (and clears the guard so
    children can re-exec). A second hop that is still older than 3.11 exits 2
    with one line instead of looping. Otherwise keeps argv and stdin via exec,
    or exits 2 with one line when no 3.11+ interpreter exists.
    """
    if sys.version_info >= MIN:
        # Drop the guard once this process is actually new enough, so children
        # started as the system python3 can still re-exec.
        os.environ.pop(GUARD, None)
        return
    if os.environ.get(GUARD):
        sys.stderr.write(INSTALL_MSG + "\n")
        raise SystemExit(2)
    py = resolve()
    if not py:
        sys.stderr.write(INSTALL_MSG + "\n")
        raise SystemExit(2)
    env = dict(os.environ)
    env[GUARD] = "1"
    try:
        os.execve(py, [py, sys.argv[0]] + sys.argv[1:], env)
    except OSError:
        sys.stderr.write(INSTALL_MSG + "\n")
        raise SystemExit(2)
