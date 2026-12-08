# 10: Autopilot sends a bounded `--ci` turn

**What to build:** Mechanical failures on delivered PRs get fixed without the owner, but never in a loop. When a ticket is blocked for red CI or a conflict and its terminal is idle, Autopilot sends `/harness:build <T> --ci` and counts the attempt in the Ledger for that PR. After two attempts without green it sends nothing more and the ticket stays blocked for the owner. Autopilot never marks the PR ready and never merges. See roadmap capability E step 2 and spec stories 51–52, 58, 60.

**Blocked by:** 08 (PR watch, notify only), 09 (the `--ci` build mode)

**Status:** waiting-on-trigger

**Trigger:** the same as 08.

- [ ] A blocked-for-CI or blocked-for-conflict ticket with an idle terminal gets one `--ci` send per pass at most
- [ ] Nothing is sent while the terminal is busy
- [ ] The attempt count is kept in the Ledger per PR and survives an Autopilot restart
- [ ] After two attempts without green, nothing more is sent and the owner is notified once that it is theirs
- [ ] Green after a `--ci` turn returns the ticket to delivered and clears the count
- [ ] Autopilot selftests cover the send, the busy terminal, the limit and recovery; `python3 selftest.py` passes; plugin version bumped
