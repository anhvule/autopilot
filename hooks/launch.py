#!/usr/bin/env python3
"""Find a Python 3.11+ interpreter and run a hook script with it.

Must stay runnable on the system `python3` even when that is 3.9: Claude Code
invokes this file via whatever `python3` is on PATH. ADR 0004.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

MIN = (3, 11)
INSTALL_MSG = "harness hooks need Python 3.11+; install it (python3.11+) or uv"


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
    """Pick the first Python 3.11+ the hooks should use, or None."""
    for name in ("python3.13", "python3.12", "python3.11"):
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


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    session_end = False
    if args and args[0] == "--session-end":
        session_end = True
        args = args[1:]
    if not args:
        print("usage: launch.py [--session-end] script.py [args...]", file=sys.stderr)
        return 0 if session_end else 2
    py = resolve()
    if not py:
        print(INSTALL_MSG, file=sys.stderr)
        return 0 if session_end else 2
    os.execv(py, [py, "-I"] + args)
    return 2  # pragma: no cover — execv does not return


if __name__ == "__main__":
    raise SystemExit(main())
