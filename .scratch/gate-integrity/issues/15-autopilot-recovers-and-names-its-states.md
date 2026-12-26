# 15: Autopilot recovers and names its states

**What to build:** Autopilot's Ledger has no dead ends and no private states. A ticket left at claimed by a crash is dispatched or released on the next pass. Every Run status in the code is in `CONTEXT.md`. A dry run changes nothing. Stories 43–45, 47.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] A claim older than its dispatch window with no terminal is dispatched once or released, and never starts a second run
- [ ] `failed`, `lost` and `adopted` are either defined in `CONTEXT.md` or removed
- [ ] `run --dry-run` opens and closes no terminal and writes no Ledger change
- [ ] The README says Autopilot has not been exercised against live Linear until it has, and lists every agent
- [ ] The tracker history query reads the last editor correctly past 50 edits
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
