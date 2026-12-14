# 08: PR watch, notify only

**What to build:** A delivered PR that goes red in CI or conflicts with its base no longer sits unnoticed. On each pass Autopilot reads the health of every delivered, unmerged PR it has a Ledger record for: green, red (with the failing check names) or conflicted. Red or conflicted moves the ticket from delivered to blocked (`CI red: <check>` or `conflicts with <base>`) and notifies once per change of state through the existing notify path and Tower. Green again moves it back to delivered. Merge cleanup is unchanged. Autopilot sends nothing to the run in this ticket. See roadmap capability E step 1 and spec stories 46–50, 59–60.

**Blocked by:** None (can start immediately, once the trigger fires)

**Status:** done (notify step landed with review-and-landing; trigger lifted by 2026-12-14 grilling)

**Trigger:** lifted — see `docs/plans/2026-12-review-and-landing-roadmap.md` Q3.

- [x] Autopilot's dependency interface gains a PR-health call; the real one reads status checks and mergeability from `gh`
- [x] Health is supplied by the Fake in Autopilot selftests (`pr_health`)
- [x] A red delivered PR moves to blocked with the failing check named, and notifies once
- [x] A conflicted delivered PR moves to blocked with the base named, and notifies once
- [x] Repeated passes in the same state send no further notices
- [x] Green again moves the ticket back to delivered
- [x] A merged PR is cleaned up exactly as before
- [x] PRs without a harness Ledger record are never read
- [x] "PR watch" is added to CONTEXT.md
- [x] Autopilot selftests cover each transition; plugin version bumped with the landing PR
