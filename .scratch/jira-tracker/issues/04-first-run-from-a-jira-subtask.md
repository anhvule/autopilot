# 04: First run from a Jira subtask

**What to build:** the chain tried once on live Jira, with the owner's OK for each step. No agent does any of this without being asked.

- Once, starting nothing: `autopilot start` with a key that does not exist says `[no-such-ticket]`, and with a real subtask that is not ready gives the right reason.
- The Roci home: the `harness` pack's intake text and notes say Jira keys. Its three commands need no change; its tests pass against the new `status --json`.
- One scratch subtask under a scratch Jira ticket, assigned to the owner with the ready marker, goes from `autopilot start` to a draft PR.
- The same once more with the marker written through Roci's Jira account, to show that such an edit counts as the owner's.

**Blocked by:** 02.

**Status:** ready-for-human (live Jira and the owner's steps)

- [ ] The two refusals were seen on live Jira, and nothing was started
- [ ] The Roci home's pack tests pass; `roci test` passes for the pack
- [ ] A scratch subtask became a draft PR, and Jira shows it In Progress
- [ ] A marker written through Roci's account started a run; one written by another account did not
- [ ] The known limits found are written in this file
