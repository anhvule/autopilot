# 08: PR watch, notify only

**What to build:** A delivered PR that goes red in CI or conflicts with its base no longer sits unnoticed. On each pass Autopilot reads the health of every delivered, unmerged PR it has a Ledger record for: green, red (with the failing check names) or conflicted. Red or conflicted moves the ticket from delivered to blocked (`CI red: <check>` or `conflicts with <base>`) and notifies once per change of state through the existing notify path and Tower. Green again moves it back to delivered. Merge cleanup is unchanged. Autopilot sends nothing to the run in this ticket. See roadmap capability E step 1 and spec stories 46–50, 59–60.

**Blocked by:** None (can start immediately, once the trigger fires)

**Status:** waiting-on-trigger

**Trigger:** a delivered PR sat red or conflicted for more than 24 hours before the owner noticed. Record that PR and the gap here, then set the status to ready-for-agent.

- [ ] Autopilot's dependency interface gains a PR-health call; the real one reads status checks and mergeability from `gh`
- [ ] The fake `gh` answers status checks and mergeability from its state file
- [ ] A red delivered PR moves to blocked with the failing check named, and notifies once
- [ ] A conflicted delivered PR moves to blocked with the base named, and notifies once
- [ ] Repeated passes in the same state send no further notices
- [ ] Green again moves the ticket back to delivered
- [ ] A merged PR is cleaned up exactly as before
- [ ] PRs without a harness Ledger record are never read
- [ ] "PR watch" is added to CONTEXT.md
- [ ] Autopilot selftests cover each transition; `python3 selftest.py` passes; plugin version bumped
