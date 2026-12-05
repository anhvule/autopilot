# 01: Entry scripts re-exec under Python 3.11+

**What to build:** Run gap G3 (plan Q11). ADR 0004's launcher covers the hooks only. `harness.py`, `hub.py`, `autopilot.py` and `tower.py` still `import tomllib` at the top, and the skills call them with plain `python3`, which is 3.9 on a stock Mac. Move the interpreter finder out of `hooks/launch.py` into one shared module. Each entry script calls it before any 3.11-only import: if the running interpreter is older than 3.11, it re-execs the same script and arguments under the first 3.11+ it finds. If it finds none, it exits non-zero with one line naming what it looked for and how to install one. `hooks/launch.py` uses the same module, so there is one finder. SKILL.md keeps plain `python3`. The local `pyver` patch on the stale checkout is discarded; its test cases may be borrowed.

**Blocked by:** None. Goes first, because without it every harness command fails on 3.9.

**Status:** ready-for-agent

- [ ] One finder module, used by `hooks/launch.py` and all four entry scripts
- [ ] Under `/usr/bin/python3` (3.9) with a 3.11+ on PATH, `harness.py --help`, `hub.py --help`, `autopilot.py --help` and `tower.py --help` each exit 0
- [ ] With no 3.11+ found (fake PATH), each exits non-zero with the one-line message and no traceback
- [ ] The re-exec keeps arguments, stdin and exit code, and cannot loop (a guard variable stops a second re-exec)
- [ ] ADR 0004 gains a note that the launcher now covers entry scripts too
- [ ] `python3 selftest.py` passes, and the launcher test also runs under `/usr/bin/python3`
