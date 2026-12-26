#!/usr/bin/env python3
"""Find a Python 3.11+ interpreter and run a hook script with it.

Must stay runnable on the system `python3` even when that is 3.9: Claude Code
invokes this file via whatever `python3` is on PATH. ADR 0004. The finder is
hooks/py311.py, shared with the entry scripts.
"""
from __future__ import annotations

import importlib.util
import os
import sys


def _load_finder():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "py311.py")
    spec = importlib.util.spec_from_file_location("_harness_py311", path)
    if spec is None or spec.loader is None:
        raise OSError("cannot load %s" % path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


try:
    _finder = _load_finder()
except Exception:  # a missing or broken finder: refuse below, never exit 1
    _finder = None

# A missing finder must not crash the import: Claude Code only blocks a tool
# call on exit 2, and doctor reads these names after importing this module.
if _finder is None:
    INSTALL_MSG = (
        "Python 3.11+ not found (looked for python3.13, python3.12, python3.11, "
        "python3, then uv); install python3.11+ or uv"
    )

    def resolve():
        return None

    def version_of(exe):
        return None
else:
    INSTALL_MSG = _finder.INSTALL_MSG
    resolve = _finder.resolve
    version_of = _finder.version_of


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
    try:
        os.execv(py, [py, "-I"] + args)
    except OSError as e:
        print("cannot run %s: %s" % (py, e), file=sys.stderr)
    return 0 if session_end else 2


if __name__ == "__main__":
    raise SystemExit(main())
