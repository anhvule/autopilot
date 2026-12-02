# 02: API adapter opt-in with per-run port-ledgered server

**What to build:** An owner can set `adapter = "api"` on the goal-first `/harness:build` path. Bootstrap/detect accepts or suggests API when appropriate. Each API run gets a ledger-assigned port (no shared default across parallel runs); a resume reclaims the same binding; two concurrent runs claim different ports. Stopping that run’s server is in scope. Generic adapter behavior is unchanged. Not a port of staged `build-api`.

**Blocked by:** 01 (Docs honesty: Autopilot present, deferred list honest).

**Status:** done

- [x] `adapter = "api"` loads via the existing adapter load path
- [x] Bootstrap/`harness-init` can detect or accept `adapter = "api"`
- [x] Per-run server binds a ledger-assigned port (no shared default across parallel runs)
- [x] Resume reclaims the same port binding recorded for the run
- [x] Two concurrent API runs claim different ports from the ledger
- [x] Stopping the run’s server works; full multi-server SessionEnd GC stays out
- [x] Generic adapter behavior is unchanged for non-API repos
- [x] Selftests cover port ledger + concurrent claim with fakes
- [x] `python3 selftest.py` passes
