# 01: Entry scripts re-exec under Python 3.11+

**What to build:** Run gap G3 (plan Q11). ADR 0004's launcher covers the hooks only. `harness.py`, `hub.py`, `autopilot.py` and `tower.py` still `import tomllib` at the top, and the skills call them with plain `python3`, which is 3.9 on a stock Mac. Move the interpreter finder out of `hooks/launch.py` into one shared module. Each entry script calls it before any 3.11-only import: if the running interpreter is older than 3.11, it re-execs the same script and arguments under the first 3.11+ it finds. If it finds none, it exits non-zero with one line naming what it looked for and how to install one. `hooks/launch.py` uses the same module, so there is one finder. SKILL.md keeps plain `python3`. The local `pyver` patch on the stale checkout is discarded; its test cases may be borrowed.

**Blocked by:** None. Goes first, because without it every harness command fails on 3.9.

**Status:** done

`hooks/py311.py` is the one finder. `hooks/launch.py` and `harness.py`, `hub.py`, `autopilot.py` and `tower.py` use it. An interpreter older than 3.11 re-execs the same script and arguments under the first 3.11+ on PATH (`python3.13`, `python3.12`, `python3.11`, then `python3`, then `uv python find '>=3.11'`), keeping stdin and the exit code. `HARNESS_PY311_REEXEC` stops a second re-exec: if that hop is still older than 3.11, it exits 2 with the same line. Once the process is actually on 3.11+, the guard is cleared so a child started as the system `python3` can re-exec too. With none found, the process exits 2 with one line naming that search and how to install one, and no traceback. A hook launch whose finder file is missing fails closed the same way (SessionEnd still exits 0). The skills still call plain `python3`.

- [x] One finder module, used by `hooks/launch.py` and all four entry scripts
- [x] Under `/usr/bin/python3` (3.9) with a 3.11+ on PATH, `harness.py --help`, `hub.py --help`, `autopilot.py --help` and `tower.py --help` each exit 0
- [x] With no 3.11+ found (fake PATH), each exits non-zero with the one-line message and no traceback
- [x] The re-exec keeps arguments, stdin and exit code, and cannot loop (a guard variable stops a second re-exec)
- [x] ADR 0004 gains a note that the launcher now covers entry scripts too
- [x] `python3 selftest.py` passes, and the launcher test also runs under `/usr/bin/python3` — Linux Python 3.12: 540 tests, 0 failures. `tests/test_entry_launcher.py` also passed under Python 3.9 and under `/usr/bin/python3`
