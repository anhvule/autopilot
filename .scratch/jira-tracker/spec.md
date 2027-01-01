# Spec: Jira is the tracker

**Status:** ready-for-agent (drafted on 2026-12-30 from the owner's word "we remove Linear, I use Jira tickets now"; the owner chose to have it built as written)

Vocabulary: [CONTEXT.md](../../CONTEXT.md). Read [ADR 0007](../../docs/adr/0007-the-run-is-not-trusted-with-its-own-gates.md) and [ADR 0008](../../docs/adr/0008-roci-is-the-owner-channel.md) first.

## Problem

The owner's tickets are in Jira now. Autopilot reads its tickets from Linear only: the pass, `autopilot start`, `autopilot ticket` and the one write (the move to "started") all go through `tracker.Linear`. So nothing the owner plans in Jira can be built. Roci is about to plan features into Jira subtasks and ask Autopilot for them one by one, and each request would be refused as `no-such-ticket`.

## Solution

Autopilot reads and writes Jira where it read and wrote Linear, and Linear goes. The three commands Roci uses (`start`, `status --json`, `answer`) keep their shape, and `version` stays 1: only the ticket ids change, to Jira keys.

| # | Ticket | Repo | Blocked by |
|---|---|---|---|
| 01 | [A Jira ticket reads as a ticket](issues/01-jira-ticket-reads-as-a-ticket.md) | autopilot | none |
| 02 | [The pass and `start` pick up from Jira](issues/02-pass-and-start-pick-up-from-jira.md) | autopilot | 01 |
| 03 | [Linear goes](issues/03-linear-goes.md) | autopilot | 02 |
| 04 | [First run from a Jira subtask](issues/04-first-run-from-a-jira-subtask.md) | autopilot and the Roci home | 02, 05 |
| 05 | [The guard denies Atlassian's dispatch tools](issues/05-guard-denies-atlassian-dispatch-tools.md) (added 2026-12-30, from the review) | autopilot | none |

## User stories

1. As the owner, I want a Jira subtask assigned to me and marked ready to be picked up, so that my tickets are built where I keep them.
2. As the owner, I want `autopilot start <KEY>` to take a Jira key, so that Roci can ask for one ticket.
3. As the owner, I want every ready check to hold on Jira as it did on Linear, so that nothing starts that I did not make ready.
4. As the owner, I want a ticket blocked by an open Jira issue not to start.
5. As the owner, I want the ticket's headings read from Jira as I wrote them, so that the contract is the ticket.
6. As the owner, I want a picked-up ticket moved to "In Progress" once, so that Jira shows it is being built.
7. As the owner, I want a ready marker that Roci wrote on my approval to count as mine, so that I approve a feature once and its tickets are built in order.
8. As the owner, I want Roci's pack to go on working without a change to its three commands.
9. As the owner, I want no Linear key asked for anywhere after this.

## Decisions

- **One tracker.** Jira replaces Linear; there is no switch between the two. A ticket id is a Jira key.
- **The Owner's edit on Jira.** The ticket is assigned to the owner, its description carries the ready marker, and the last change to the description in the issue's changelog is by the owner's account. Jira's changelog names one author for each change, so the "group of several people" case of Linear is gone.
- **Roci's edit is the owner's.** Roci acts in Jira with the owner's own account, and writes the ready marker only after the owner approved the feature's tickets in Roci, one ticket at a time. Autopilot cannot tell that edit from one typed by hand, and does not try: it is the same decision as "an answer in Roci counts as the owner's" in ADR 0008. This needs a new ADR, accepted by the owner, because it adds a way to make an Owner's edit.
- **States.** Jira's status categories stand in for Linear's state types: "To Do" is picked up from, "In Progress" too, "Done" is closed. The one write is a transition to the first status of category "In Progress".
- **Blockers.** An issue link of the kind "is blocked by" to an issue not in category "Done". A subtask is not blocked by its parent.
- **The repo.** As today, from the ticket's own text and the config; the Jira project key takes the place of the Linear team key where that was used.
- **The description.** Jira Cloud gives it as a document tree. It is turned into text with its headings, lists, tables and code blocks kept, since the contract needs them (`contract_text`). The Owner's notes block is cut as before.
- **The secret** is a Jira API token from the Keychain under a service name of the harness's own, never Roci's entry. The site and the account's email are in Autopilot's config.

## Out of scope

- Reading both trackers.
- Tower's notices: whether they follow to Jira is still tower-m3-m4 05. This spec only takes the Linear client away from under it (ticket 03).
- Creating Jira issues. Autopilot's writes stay at one: the move to "In Progress".
- Roci's side: creating the subtasks and writing the marker is in the Roci repo's feature-planning tickets.

## Testing

Each ticket ends with a green `python3 selftest.py`, on a stand-in for Jira that returns the shapes real Jira returns. One live check with the owner's OK, as for Linear: an unknown key, and a real ticket that is not ready, start nothing (ticket 04).

## Not checked while drafting

Read: `tracker.py`, the `Linear` class and `contract_text` in `autopilot/autopilot.py`, the roci-owner-channel tickets, and the Roci home's `harness` pack. Not read: `tower/tower.py` (22 lines name Linear), `skills/build/scripts/trigger.py`, the ready checks in `Pass.ready` line by line. Ticket 03's list of places comes from a search for the word, not from reading each.
