# 15: Autopilot recovers and names its states

**What to build:** Autopilot's Ledger has no dead ends and no private states. A ticket left at claimed by a crash is dispatched or released on the next pass. Every Run status in the code is in `CONTEXT.md`. A dry run changes nothing. Stories 43–45, 47.

**Blocked by:** None (can start immediately)

**Status:** done

**Decided by the owner, 2026-12-27:**

- A crashed claim with no window and no run is released, so the ready checks run on it again. It is not started directly.
- With a window and no run folder: when nothing was typed, the window is closed and the ticket released. When the command may have been typed, Autopilot waits 10 minutes, then blocks the ticket, leaves the window alone and tells the owner.
- Failed and lost both wait for `reset`, with no automatic retry. `reset` then really restarts: a lost run goes on from its run folder, and a failed ticket's unused window is closed first.
- Autopilot has already run against live Linear, and the README says so.

- [x] A claim older than its dispatch window with no terminal is dispatched once or released, and never starts a second run
- [x] `failed`, `lost` and `adopted` are either defined in `CONTEXT.md` or removed
- [x] `run --dry-run` opens and closes no terminal and writes no Ledger change
- [x] The README says Autopilot has not been exercised against live Linear until it has, and lists every agent
- [x] The tracker history query reads the last editor correctly past 50 edits
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
