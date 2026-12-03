# 16: API clear `.harness-dev.log` on stop

**What to build:** When an API run's server is stopped (`harness api server stop`, SessionEnd `shutdown`, or cleanup release), remove the worktree `.harness-dev.log` so the next boot starts a fresh append log. A missing log is a silent no-op. Restart-before-boot (stale/unhealthy reuse path) may clear too — the new boot re-creates the file. Not wip→specs promotion, not live upstream-probe calls.

**Blocked by:** 12 (API server log to worktree `.harness-dev.log`).

**Status:** done

- [x] `server stop` removes `<ROOT>/.harness-dev.log` when present
- [x] SessionEnd `shutdown` removes the log for each stopped root
- [x] Cleanup release clears the log the same way
- [x] Missing log on stop is silent (exit 0)
- [x] Selftests cover stop / shutdown clear + missing-log no-op
- [x] `python3 selftest.py` passes
