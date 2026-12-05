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
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_finder = _load_finder()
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
    os.execv(py, [py, "-I"] + args)
    return 2  # pragma: no cover — execv does not return


if __name__ == "__main__":
    raise SystemExit(main())
