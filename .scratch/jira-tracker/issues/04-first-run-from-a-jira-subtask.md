# 04: First run from a Jira subtask

**What to build:** the chain tried once on live Jira, with the owner's OK for each step. No agent does any of this without being asked.

- Once, starting nothing: `autopilot start` with a key that does not exist says `[no-such-ticket]`, and with a real subtask that is not ready gives the right reason.
- The Roci home: the `harness` pack's intake text and notes say Jira keys. Its three commands need no change; its tests pass against the new `status --json`.
- One scratch subtask under a scratch Jira ticket, assigned to the owner with the ready marker, goes from `autopilot start` to a draft PR.
- The same once more with the marker written through Roci's Jira account, to show that such an edit counts as the owner's.

**Blocked by:** 02, and 05 before any run is started.

**One sitting (owner, 2026-12-30):** the two run boxes below are ticked together with the last boxes of roci-owner-channel 04 and live-proving 04: the subtask is asked for in Telegram, and its marker is written through Roci.

**Status:** ready-for-human (live Jira and the owner's steps)

- [x] The two refusals were seen on live Jira, and nothing was started
- [x] The Roci home's pack tests pass; `roci test` passes for the pack
- [ ] A scratch subtask became a draft PR, and Jira shows it In Progress
- [ ] A marker written through Roci's account started a run; one written by another account did not
- [ ] The known limits found are written in this file

## Tried on 2026-12-30, with 0.7.94

- **Live Jira, starting nothing.** Jira accepted the token, and its account is the configured owner's. The search for ready tickets ran and found none. `autopilot start` with a key that does not exist said `will not start [no-such-ticket]`, and with a real ticket that has no marker `will not start [no-ready-marker]`. Both exited 1. After it there was no request, no Ledger and no change in Jira.
- The real ticket was a task, not a subtask: no subtask was assigned to the owner yet.
- **The Roci home**, with the pack still paused and nothing changed there: `roci test` 9 of 9, `test_pack.py` 54 of 54 with the real Autopilot, `test_restarts.py` 8 of 8. The pack passes on what `waits_for` says without comparing it, so the new `jira-cannot-be-read` needs nothing. It names no tracker to the owner. `NOTES.md` has one dated line about a try on live Linear, which stays.
- **Not tried yet:** a subtask, a ticket with a marker, the move to In Progress, and who made the last edit.
