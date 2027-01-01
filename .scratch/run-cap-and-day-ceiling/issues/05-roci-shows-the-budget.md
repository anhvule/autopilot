# 05: Roci says when a request waits for tomorrow, and what the day has used

Status: ready-for-agent
Blocked by: 04

**Built in the Roci repo**, in its pack `autopilot`. This file is the ticket; its copy there holds the answer.

**What to build:** with ticket 04 a request can wait because the day's ceiling is reached. The pack would say "still
waits" with a reason it does not know, and the owner could not tell a full day from a stuck loop.

- A request whose `waits_for` is `daily-ceiling` is told once, quietly: the ticket waits until the day ends, the use and
  the ceiling from `budget`, and the one command that lets it start today (`autopilot extend --today <n>`), with the
  path the pack has. It is no question: only the owner's terminal can raise the ceiling.
- When the request is taken, the quiet line that exists for "waits no more" says so.
- `budget.reached` turning true while no goal waits is told nowhere by the pack: Autopilot tells the owner itself.
- The warning of ticket 03 (`warned`) and a ticket's `cap` are read past and named in the pack's list of keys it does
  not show, with the reason.
- Every key is optional: an Autopilot without `budget` brings the cards of today.
- The status fixtures under `tests/fixtures/autopilot_status/` are copied again from Autopilot, as their README says.

**Done when**

- [ ] A scenario: a request that waits for the ceiling is told once, with the command; after the day ends it is taken
      and the quiet line follows; nothing is told twice after a restart.
- [ ] A scenario with an Autopilot that has no `budget`: the cards are those of today.
- [ ] The Roci repo's full test run, lint, and each home's pack suites pass.
