# 08: API inspector port pairs on the ledger

**What to build:** The API port ledger assigns a **port pair** per run: a localhost server port (from 8800) and an inspector port (from 9300). Resume reclaims the same pair; concurrent runs claim distinct pairs. `{inspector}` expands in commands the same way `{port}` does. The worktree root gets a `.harness-port` file (`port inspector pid`) for operators. Legacy single-port ledger rows still load and gain an inspector on next claim. Not DB migrations, and not auto-injecting a debugger flag when `{inspector}` is unused.

**Blocked by:** 07 (API SessionEnd multi-server GC).

**Status:** done

- [x] Ledger rows record both `port` and `inspector` (pair claim from 8800 / 9300)
- [x] Resume reclaims the same port+inspector pair
- [x] Two concurrent API runs claim different pairs (no shared inspector default)
- [x] `{inspector}` expands via run state after `server start` (optional in `[api] server`)
- [x] Worktree root `.harness-port` is written as `port inspector pid` on start; cleared on stop/cleanup release
- [x] Legacy ledger rows without inspector still parse; next claim fills inspector
- [x] SessionEnd shutdown / gc / per-ticket stop keep working with the new column
- [x] Selftests cover pair claim, resume, concurrent pairs, expand, `.harness-port`, legacy upgrade
- [x] `python3 selftest.py` passes
