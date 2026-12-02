# 10: API secrets-cmp warn on server start

**What to build:** On API `server start`, after claiming the port pair and before migrate/boot, compare each script-copied secrets file in the worktree against the same path in main (`cmp`-style). Drift or a missing side prints a WARN naming the file — never print values, never auto-resync, never fail start. Matching files are silent. Empty/missing secrets is a no-op. Already-running start skips the check. Not OpenAPI health wait.

**Blocked by:** 09 (API local DB migrations on server start).

**Status:** done

- [x] `server start` warns when a `worktree.copy` secrets file differs from main (or one side is missing)
- [x] WARN names the file only; secret values never appear in stdout/logs from this check
- [x] Worktree file is left alone (no auto-resync / no copy-back)
- [x] Matching secrets and empty copy list are silent; start still exits 0
- [x] Already-running `server start` skips secrets-cmp (same short-circuit as migrate)
- [x] Warn runs after port claim and before migrate/boot
- [x] Selftests cover match, drift, missing worktree/main file, noop, already-running, order vs migrate
- [x] `python3 selftest.py` passes
