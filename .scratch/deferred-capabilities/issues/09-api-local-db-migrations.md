# 09: API local DB migrations on server start

**What to build:** On API `server start`, when `[api] migrate` is set, run that command in the worktree after claiming the port pair and before booting the server (idempotent local DB migrations, including the run's own new ones). Optional standalone `harness api migrate <T>`. Empty/missing migrate is a no-op. An already-running server skips migrate. A non-zero migrate aborts start (no server left up). Not remote migrations, not framework auto-detect, not secrets-cmp / OpenAPI health wait.

**Blocked by:** 08 (API inspector port pairs on the ledger).

**Status:** done

- [x] Optional `[api] migrate` command runs in the worktree on `server start` (after port claim, before boot)
- [x] Standalone `harness api migrate <T>` runs the same command
- [x] Empty/missing `[api] migrate` is a no-op; already-running `server start` skips migrate
- [x] Non-zero migrate exits non-zero and leaves no server process up
- [x] `{port}` / `{inspector}` expand in the migrate command when present
- [x] Selftests cover migrate-before-boot, skip when idle/already-up, failure abort, standalone
- [x] `python3 selftest.py` passes
