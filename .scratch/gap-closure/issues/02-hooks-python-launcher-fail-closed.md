# 02: Hooks find Python 3.11+ and fail closed

**What to build:** Gap analysis D1, decided in ADR 0004. Every hook runs through a launcher that finds a Python 3.11+ interpreter: `python3.13`, `python3.12`, `python3.11`, `python3` if new enough, then `uv python find '>=3.11'`. With none found, a guarded tool call is refused (exit 2) with one line saying to install Python 3.11+. Any failure inside the guard itself, imports included, is also a refusal, never exit 1. The SessionEnd hook logs and exits 0 instead, so closing a session never blocks. `harness doctor` names the interpreter the hooks will use.

**Blocked by:** 01 (Green suite on macOS).

**Status:** ready-for-review

- [x] With only a fake 3.9 `python3` on `PATH`, a guarded `Read` of `.env` exits 2 with the install message
- [x] With 3.11+ available only under a versioned name, the guard runs and behaves exactly as today
- [x] An exception raised inside the guard exits 2
- [x] The SessionEnd hook with no suitable Python exits 0 and says why
- [x] `harness doctor` prints the interpreter the hooks will use
- [x] Tested through the hook command as Claude Code runs it (test point A)
- [ ] `python3 selftest.py` passes
