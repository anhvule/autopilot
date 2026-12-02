# 07: API SessionEnd multi-server GC

**What to build:** On API runs, the port ledger records the owner session id. A SessionEnd-style `shutdown` stops **only that session's** servers across every run it started, while keeping port bindings for resume. `gc` reaps ledger rows whose worktree root is gone. Per-ticket `stop` / cleanup stay unchanged. Not a full port of staged `ensure-dev.sh` (no inspector ports, no DB migrations).

**Blocked by:** 02 (API adapter opt-in with per-run port-ledgered server).

**Status:** done

- [x] Ledger rows record an owner session id when a server starts
- [x] `harness api server shutdown` stops only that session's servers; other sessions stay up; ledger bindings survive
- [x] `harness api server gc` removes ledger rows whose root directory is gone (and stops orphaned pids)
- [x] Per-ticket `stop` / resume / cleanup behavior is unchanged
- [x] SessionEnd hook invokes shutdown for API harness repos (no-op elsewhere)
- [x] Selftests cover multi-server same-session shutdown vs other-session isolation + gc of gone roots
- [x] `python3 selftest.py` passes
