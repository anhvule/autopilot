# 02: The pass and `start` pick up from Jira

**What to build:** Autopilot's pass, `start` and its one write use Jira. `status --json` and `answer` keep their shape, with Jira keys as ticket ids.

- The pass asks Jira for the owner's issues in the "To Do" and "In Progress" categories, subtasks included, and runs the same `Pass.ready` on each.
- `start <KEY>` reads one issue by key and runs the same checks. Every reason it can print today has its Jira case: not assigned to the owner, no ready marker, edited last by somebody else, no repo named, closed, blocked by another ticket, no such ticket, Jira cannot be read.
- Picking a ticket up moves it to the first status of category "In Progress", once. A workflow with no such transition is reported and does not stop the run.
- The Owner's edit: the last change to the description is by the owner's account. An edit made through Roci with that account counts; the new ADR says why.
- Config: the Jira site, the email and the owner's account id. `check` says what is missing.
- `version` in `status --json` stays 1.

**Blocked by:** 01.

**Status:** ready-for-agent

- [ ] A ready subtask assigned to the owner is picked up by the next pass, once, and moved to In Progress
- [ ] Each failed check prints its reason on a Jira ticket, for the pass and for `start`
- [ ] A ticket edited by another account after the owner's edit is not started
- [ ] A ticket blocked by an open issue is not started, and starts after that issue is done
- [ ] `status --json` on a ledger of Jira tickets is valid, `version` 1, and the Roci home's pack tests pass against it unchanged
- [ ] A ledger that still holds Linear tickets loads; those tickets are shown and not asked about in Jira
- [ ] A new ADR on the Owner's edit made through Roci is written for the owner to accept
- [ ] `skills/autopilot/SKILL.md` and `CONTEXT.md` say Jira where they said Linear for these commands; `python3 selftest.py` passes; plugin version bumped
