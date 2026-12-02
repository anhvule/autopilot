# 12: API server log to worktree `.harness-dev.log`

**What to build:** On API `server start`, the boot process logs to the worktree root `.harness-dev.log` (append), not `task/<T>/logs/api-server.log`. Fail messages for bind/health point at that path. Bootstrap/excludes keep `.harness-dev.log` git-excluded. Not e2e DB seed, not coverage-map generation, not clearing the log on stop.

**Blocked by:** 11 (API OpenAPI health wait on server start).

**Status:** done

- [x] `server start` appends stdout/stderr (and the `$ cmd` line) to `<ROOT>/.harness-dev.log`
- [x] Bind/health failure messages cite `.harness-dev.log` (not `task/.../api-server.log`)
- [x] `task/<T>/logs/api-server.log` is no longer written by `server start`
- [x] `.harness-dev.log` is on the git exclude list (`ensure_excludes` / doctor)
- [x] Selftests cover happy-path log content, failure path citation, and exclude
- [x] `python3 selftest.py` passes
