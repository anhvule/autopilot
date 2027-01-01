# Live proving: handoff between sessions

Read this, then [the plan](../../docs/plans/2026-12-live-proving.md), then only the ticket you work on. Update this file when a ticket changes state.

## Where it stands (2026-12-29)

**Roci is the owner channel and calls Autopilot; Tower does not run** ([ADR 0008](../../docs/adr/0008-roci-is-the-owner-channel.md)). The owner decided this on 2026-12-29. It adds five tickets. The first four come before Live trial 1:

| Ticket | State |
|---|---|
| roci-owner-channel [01](../roci-owner-channel/issues/01-autopilot-status-json.md), `status --json` | Done |
| roci-owner-channel [02](../roci-owner-channel/issues/02-autopilot-answer.md), `answer` | Done |
| roci-owner-channel [03](../roci-owner-channel/issues/03-autopilot-start.md), `start` | Done |
| roci-owner-channel [04](../roci-owner-channel/issues/04-roci-pack-calls-autopilot.md), Roci's pack | Built and in the Roci home, paused. **The owner's steps are next**: `packs/harness/NOTES.md` there. The owner's `build-cairn` worker stays as it is |
| roci-owner-channel [05](../roci-owner-channel/issues/05-wait-clear-settles-one-question.md), a small gap in `wait clear` | Done |
| roci-owner-channel [06](../roci-owner-channel/issues/06-go-and-redirect-settle-one-question.md), the same gap in `go` and `redirect` | Done |

Eight older tickets are open, and coding alone finishes none of them now:

| Ticket | Waits for |
|---|---|
| live-proving [04](issues/04-live-trial-setup.md), setup for Live trial 1 | roci-owner-channel 04 and the owner |
| live-proving [05](issues/05-live-trial-1.md), Live trial 1 | 04. Attended |
| live-proving [06](issues/06-trial-1-findings-fixed.md), trial 1's findings | 05. Agent work |
| live-proving [07](issues/07-trial-2-prerequisites.md), what trial 2 needs | 05, then the owner |
| live-proving [08](issues/08-live-trial-2.md), Live trial 2 | 06 and 07. Attended |
| live-proving [09](issues/09-trial-2-findings-fixed.md), trial 2's findings | 08. Agent work |
| [harness-completion 13](../harness-completion/issues/13-first-live-run.md), first live run | Closes with 06 |
| [tower-m3-m4 05](../tower-m3-m4/issues/05-tower-shadow-week-then-live-sends.md), Tower's shadow week | On hold. Decided again after Live trial 1 |

review-quality 05 closes with the PR that adds this file (#140): the owner kept the stricter rule for a review with no starting commit.

## Decided on 2026-12-30, after a review of all tickets

The table above says Linear where the tracker is Jira now ([jira-tracker](../jira-tracker/spec.md), built on 2026-12-30).

- **ADR 0009 is accepted.** A change by the owner's Jira account is the Owner's edit, whoever typed it. jira-tracker 02 is `done`.
- **A ticket is done when its boxes are ticked on live services,** not when it is merged. `docs/agents/triage-labels.md` has `done`, `resolved` and `in-progress` now.
- **One sitting** ticks the last boxes of roci-owner-channel 04, jira-tracker 04 and live-proving 04: one scratch Jira subtask, asked for in Telegram, with its marker written through Roci.
- **[jira-tracker 05](../jira-tracker/issues/05-guard-denies-atlassian-dispatch-tools.md) comes before that sitting.** Under a server named with an id, the guard lets a run call Atlassian's `executeWrite`, which can edit a Jira issue as the owner.
- The line in `run-files.md` (jira-tracker 03) waits for the next scoring. Tower (tower-m3-m4 05) stays on hold until after Live trial 1.
- Old stashes, worktrees and branches: the owner decides on each. Nothing was deleted.

## How far ticket 04 is

Checked on the owner's Mac on 2026-12-29, reading only:

- Done: the Linear key is in the Keychain, `~/.harness/autopilot/config.toml` is written, and `autopilot check` prints OK and exits 0. Each scratch ticket must name its repo, because both repos share one Linear team and the config gives neither a `team`.
- To settle: Spendly and `cosmos-transit-backend` are both on `main`, with 10 and 2 untracked files or folders. In `cosmos-transit-backend` they are `.claude/` and `.harness/`. Spendly also has docs, scripts and tickets.
- Not checked: `doctor` on either repo, `doctor --full` on Spendly, the simulator pin, and `autopilot.py run --once --dry-run`.
- Do not give Tower the bot Roci uses. Telegram hands each message to one reader only, so both would lose some.

## Next steps

1. Owner: say whether `fix` and `lane quick`, which have a smaller gap of the same kind (the table in roci-owner-channel 05), get a ticket.
2. Owner: merge and pull roci-owner-channel 01 to 03, then follow the steps in Roci's `packs/harness/NOTES.md`.
3. Agent or owner, at any time: `doctor` on both repos, then the dry run. Tick 04's boxes from what they print.
4. Owner, attended: Live trial 1. First run the full suite on macOS on the commit the trial runs from, and name that commit in ticket 05.
5. Agent: each P1 or P2 finding becomes a ticket here, from the first free number, now 11 (ticket 06).

## Building tickets with Gas Town

Gas Town is set up on the owner's Mac in `~/gt`, with an `autopilot` rig. It built pr-lifecycle 06–12 and live-proving 01–03 and 10. It built roci-owner-channel 01–03 and 05 too. 04 changes the owner's Roci home, which is not that rig's repo.

- Workers run Opus. They finish into a local mirror, `~/gt/autopilot-push.git`, not GitHub. A separate overseer session reviews the branch, pushes it and opens the PR.
- The rules for a worker are in `~/gt/tickets-live-proving/WORKER.md`, with one brief for each ticket beside it. Step 1 there names a base branch and commit from before live-proving 01–03 and 10 merged: **give each new brief a new base**, as the brief for 10 did.
- Two tickets may run at once only when their briefs name separate files. No worker uses more than 4 test jobs.
- An edit to `agents/`, `skills/build/references/run-files.md` or `evals/cases/` makes reviewer scores out of date, and CI then fails until they are run again. Ask the owner first: a full scoring is 42 reviewer runs.
- When a ticket closes or changes a rule, search `.scratch/` and `docs/` for the old wording. #140 first missed a line in review-quality's spec that way.

## Loose ends

- `.scratch/deferred-capabilities/spec.md` is committed since 2026-12-30, as `done`.
- Two boxes are open on tickets that are `done`: the macOS suite in gap-closure 01 and harness-completion 01. live-proving 01 has since shown it. A third, in pr-lifecycle 11, differs from what was built, and its ticket says why.
- Older branches, stashes and worktrees wait for the owner: see "Owner actions" in the plan.
