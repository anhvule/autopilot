#!/usr/bin/env python3
"""Find a Python 3.11+ interpreter. Must stay runnable on Python 3.9.

hooks/launch.py and the entry scripts share this finder (ADR 0004).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

MIN = (3, 11)
NAMES = ("python3.13", "python3.12", "python3.11")
# Set on the re-exec'd process so an interpreter that still reports < 3.11 cannot loop.
GUARD = "HARNESS_PY311_REEXEC"
INSTALL_MSG = (
    "Python 3.11+ not found (looked for python3.13, python3.12, python3.11, "
    "python3, then uv); install python3.11+ or uv"
)


def version_of(exe):
    """Return (major, minor) for exe, or None if it cannot be probed."""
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
    for name in NAMES:
        path = shutil.which(name)
        if path:
            ver = version_of(path)
            if ver and ver >= MIN:
                return path
    path = shutil.which("python3")
    if path:
        ver = version_of(path)
        if ver and ver >= MIN:
            return path
    uv = shutil.which("uv")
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
