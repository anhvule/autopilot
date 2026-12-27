#!/usr/bin/env python3
"""Run a hook script on Python 3.11+, in this process when this Python is new enough.

Must stay runnable on the system `python3` even when that is 3.9: Claude Code
invokes this file via whatever `python3` is on PATH. ADR 0004. An older Python
starts this file again under the one hooks/py311.py finds or remembers, so the
script always runs here. Loading it through the import system keeps its compiled
form: Python compiles a script it is given directly on every start.

This file runs on every tool call, so it imports nothing it does not need.
"""
from __future__ import annotations

import os
import sys

MIN = (3, 11)
# How the interpreter now running was chosen: from the cache, or by the full lookup.
CACHED = "--from-cache"
FOUND = "--from-lookup"
NO_FINDER_MSG = (
    "Python 3.11+ not found (looked for python3.13, python3.12, python3.11, "
    "python3, then uv); install python3.11+ or uv"
)


def finder():
    """hooks/py311.py, or None when it is missing or broken: the caller refuses, never exits 1."""
    try:
        from importlib.machinery import SourceFileLoader
        from types import ModuleType
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "py311.py")
        mod = ModuleType("_harness_py311")
        SourceFileLoader(mod.__name__, path).exec_module(mod)
        return mod
    except Exception:
        return None


def hooks_python():
    """(interpreter the hooks run on, or None; the line that says none was found). For doctor."""
    find = finder()
    if find is None:
        return None, NO_FINDER_MSG
    first = find.which("python3")  # what hooks.json starts
    if first and (find.version_of(first) or (0, 0)) >= MIN:
        return first, ""
    return find.resolve(), find.INSTALL_MSG


def run(script, args):
    """Run `script` as the main program of this process."""
    from importlib.machinery import SourceFileLoader
    main_module = type(sys)("__main__")
    main_module.__file__ = script
    code = SourceFileLoader("__main__", script).get_code("__main__")
    sys.argv = [script] + args
    sys.modules["__main__"] = main_module
    exec(code, main_module.__dict__)


def start_newer(tried, args):
    """Replace this process with Python 3.11+. Returns the reason when that is not possible."""
    find = finder()
    if find is None:
        return NO_FINDER_MSG
    if tried == FOUND:  # the full lookup already chose this one, and it is still too old
        return find.INSTALL_MSG
    again = [os.path.abspath(__file__)]
    py = "" if tried == CACHED else find.cached()
    if py:
        try:
            os.execv(py, [py, "-I"] + again + [CACHED] + args)
        except OSError:
            pass  # gone or broken since: look again
    py = find.resolve()
    if not py:
        return find.INSTALL_MSG
    find.remember(py)
    try:
        os.execv(py, [py, "-I"] + again + [FOUND] + args)
    except OSError as e:
        return "cannot run %s: %s" % (py, e)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    tried = args.pop(0) if args and args[0] in (CACHED, FOUND) else ""
    session_end = bool(args) and args[0] == "--session-end"
    script = args[1:] if session_end else args
    if not script:
        print("usage: launch.py [--session-end] script.py [args...]", file=sys.stderr)
        return 0 if session_end else 2
    if sys.version_info < MIN:
        print(start_newer(tried, args), file=sys.stderr)
        return 0 if session_end else 2
    try:
        run(script[0], script[1:])
    except Exception as e:  # a script that cannot be read or compiled: never exit 1
        print("cannot run %s: %s" % (script[0], e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
