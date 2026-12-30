# 02: The pass and `start` pick up from Jira

**What to build:** Autopilot's pass, `start` and its one write use Jira. `status --json` and `answer` keep their shape, with Jira keys as ticket ids.

- The pass asks Jira for the owner's issues in the "To Do" and "In Progress" categories, subtasks included, and runs the same `Pass.ready` on each.
- `start <KEY>` reads one issue by key and runs the same checks. Every reason it can print today has its Jira case: not assigned to the owner, no ready marker, edited last by somebody else, no repo named, closed, blocked by another ticket, no such ticket, Jira cannot be read.
- Picking a ticket up moves it to the first status of category "In Progress", once. A workflow with no such transition is reported and does not stop the run.
- The Owner's edit: the last change to the description is by the owner's account. An edit made through Roci with that account counts; the new ADR says why.
- Config: the Jira site, the email and the owner's account id. `check` says what is missing.
- `version` in `status --json` stays 1.

**Blocked by:** 01.

**Status:** done (the owner accepted ADR 0009 on 2026-12-30; what is not yet tried on live Jira is ticket 04's)

- [x] A ready subtask assigned to the owner is picked up by the next pass, once, and moved to In Progress
- [x] Each failed check prints its reason on a Jira ticket, for the pass and for `start`
- [x] A ticket edited by another account after the owner's edit is not started
- [x] A ticket blocked by an open issue is not started, and starts after that issue is done
- [x] `status --json` on a ledger of Jira tickets is valid, `version` 1, and the Roci home's pack tests pass against it unchanged (the pack's tests ran on 2026-12-30 against 0.7.94: see ticket 04)
- [x] A ledger that still holds Linear tickets loads; those tickets are shown and not asked about in Jira
- [x] A new ADR on the Owner's edit made through Roci is written for the owner to accept
- [x] `skills/autopilot/SKILL.md` and `CONTEXT.md` say Jira where they said Linear for these commands; `python3 selftest.py` passes; plugin version bumped (0.7.91)

## What was decided

- **The search only finds tickets.** Jira says its search can be behind recent edits. Its text beside a newer changelog could give somebody else's words the owner's name. So each found ticket is read again by itself, the issue first and then its changelog.
- **Only tickets with a marker are read in full.** The others would be refused silently anyway, and each full read is two requests or more. A ticket that was asked for is always read, marker or not.
- **All pages of the search are read,** the oldest ticket first. The search is `/rest/api/3/search/jql`; the older `/search` is being removed by Atlassian.
- **The move.** Only a ticket in "To Do" is moved, to the first transition that leads to a status of the category "In Progress". One that is there already, as in "In Review", stays. Jira has to confirm the move with 204. Anything else is told once, and the run goes on.
- **A ticket in the Ledger has `tracker: jira`.** One without it came from Linear. Nothing about it is asked or written in Jira, where the same key can be another issue.
- **`check`** names a missing `owner`, `site` or `email`. It does not look for the token, so that it never opens the Keychain. A pass or a `start` without a token says so.
- **ADR 0009** was proposed with this ticket. The owner accepted it on 2026-12-30.

## What differs

- `waits_for` says `jira-cannot-be-read` where it said `linear-cannot-be-read`. The shape and `version` are the same. If Roci's pack compares that word, it needs the new one.
- The Linear client is still there, for `autopilot ticket` without `[jira]`, until ticket 03.

## Known limits

- **Only reading was tried on live Jira** (ticket 04, 2026-12-30): the login, the search, and single issues with their changelog. The move to In Progress was not, and no ticket with a marker was there to be found.
- A ready marker can be missed until Jira's search has caught up. `autopilot start` does not wait for that.
- One issue that cannot be read stops the pickup of all in that pass, and is told as "Jira cannot be read".
- A transition that asks for a field is refused by Jira. It is told, and the owner moves the ticket.
- A Linear ticket in the Ledger keeps its key. A Jira issue with the same key is not picked up until `autopilot reset <T>`.
