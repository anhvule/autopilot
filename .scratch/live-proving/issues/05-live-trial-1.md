# 05: Live trial 1

**What to build:** The half of harness-completion 13 that never ran: Autopilot dispatching from Jira (Linear until 2026-12-30), an API repo, and the owner channel. Attended, on the owner's Mac. Harness-completion 13 keeps the checklist; this ticket says what the trial holds.

Four scratch tickets, written in Jira as subtasks with owner's notes (plan Q14, which said Linear):

| Repo | Ticket | Why |
|---|---|---|
| Spendly | One visible UI change | The design gate and the Verifier's reviewers run on a real PR head. Gate integrity (#118) owes this |
| Spendly | One logic-only change | The control: no design gate |
| cosmos-transit-backend | Add an OpenAPI spec for a few routes | A small real API run, and it lets Live trial 2 use contract-diff |
| cosmos-transit-backend | One small behaviour change behind a route | Port ledger, secrets by script, localhost Proofs, a probe |

Two tickets are asked for in Roci and two are picked up from Jira by Autopilot itself. Roci is the owner channel for all four, and Tower does not run (ADR 0008, plan Q24). Each run goes on to a draft PR, a wait on the owner, or a failure. Every PR stays a draft.

Every failure, stall or manual rescue becomes a row under `## API half and Autopilot` in `.scratch/harness-completion/live-run-findings.md`, with what happened, the evidence and a priority. Contract-diff cannot run in this trial, because the repo has no OpenAPI file yet; that goes on the list of Proofs the trial could not do.

**Blocked by:** 02 (baseline scores), 04 (setup).

**Status:** ready-for-human

- [ ] Four Jira tickets were dispatched by Autopilot, two of them asked for in Roci, and each ended in a draft PR, a wait or a recorded failure
- [ ] The Verifier decided each claimed run, and its Verification is on disk
- [ ] Every wait, failure and delivery reached the owner in Roci, once
- [ ] At least one wait was ended by a tap in Roci. If no run waited, that is written down as not tried
- [ ] `live-run-findings.md` has a row for every failure, stall and rescue, each with a priority
- [ ] The Proofs the trial could not do are listed
- [ ] The suite was green on macOS on the commit the trial ran from, and that commit is named here
