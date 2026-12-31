# Spec: what live trial 1 of the bug investigation showed, fixed

**Status:** ready-for-agent

Source: live trial 1 on 2026-12-31 (`.scratch/bug-reproduction/live-trial-findings.md`, rows 1 to 30) and the grilling with the owner in the roci session of the same day (questions 1 to 30, every recommended answer taken). Vocabulary: `CONTEXT.md` (Verifier, Verification, Hotfix, Forward-port, Control ref, Pre-existing finding, Did not run, Owner token, Solo repo, Retry cap, Handoff). Architecture: ADR 0006, ADR 0007, ADR 0008.

## Problem Statement

One bug went from Roci's form to a verified fix. The investigation was right and the fix was small. But after the owner's tap on "Fix it" the owner was needed nine times, four of them in a terminal, and three times a card or a file said something the records contradicted:

- The Verifier measured a Hotfix from the repo's base branch, so its reviews covered the whole release and one finding in unchanged code blocked the fix (row 26).
- No config was approved, which showed only after two hours; the repo called itself Solo with nothing committed (rows 18, 19).
- A passed Verification left the owner's wait in place, so a delivered ticket showed as blocked (row 30).
- A command that never ran counted as a test failure, three times (rows 11, 29).
- A Hotfix whose bug `main` never had still owed an empty second pull request (row 13).
- A blocking question after "go" never reached the owner; the run closed it as the owner (row 10).
- The result said the control passed on a release that does not have the feature (row 9), and the handoff said "Good to ship" before any Verification (row 20).
- Roci showed the last log line of a paused run, said "Nothing waits on you" while the owner had to run a command, and nothing said plainly that no loop was running (rows 1, 12, 25, 28).

## Solution

Twelve tickets here, three in roci's core (`.scratch/bug/issues/` 11 to 13). Decisions, each the owner's:

1. **Scope.** The untrue statements, the needless terminal trips and what Roci shows. The small rows are listed under "Later" and get no ticket.
2. **Done.** A second live trial on another bug: from "Fix it" to delivered the owner acts at most three times, none in a terminal, and no card or handoff says what the records contradict. Each ticket is fixed and then seen working live.
3. **A Hotfix's base.** The Verifier measures a Hotfix from the branch its pull request targets. That target is legitimate only when its name matches `[release] branch_template` of the trusted config. A finding in code the Hotfix did not change is a Pre-existing finding: the owner is told, the pull request is not blocked.
4. **Solo and Team.** A Solo repo commits its harness files. A repo that says Solo without a committed config is refused at bootstrap, by doctor and at the start of a run.
5. **A blocking question** always reaches the owner, with an earlier answer of theirs as the first choice. In a run Autopilot started, only an Owner token or the Owner channel closes it.
6. **The Forward-port** is settled by a second pull request or by the owner's recorded choice that there is nothing to port. No empty pull request.
7. **Did not run** is no failure: it never counts towards a Retry cap, before or after a clear, and is tried once more before anyone is told.
8. **The control is "not applicable"** when the Control ref does not have the feature. The harness proposes it, the run gives the reason. Roci's core learns the value before this repo writes it.
9. **A wait no button can answer** shows in Roci as waiting on the owner, with the command to run and one button, "I ran it, look again". A passed Verification ends the wait it answers.
10. **The handoff's last sentence** is the run's claim, never a verdict.
11. **How it is built.** One agent on this repo and one on roci's core, each ticket test-first as its own pull request, in a worktree and never in the checkout the loop runs from. Nothing is pulled there and nothing restarted until the owner says so before trial 2.

## Outside these tickets

- The repo of the trial gets its `.harness/` committed (without what names one machine) and a `[release] branch_template`: one pull request there, after tickets 02 and 03.
- Its flaky UI test is diagnosed and fixed there as an ordinary pull request before trial 2.
- The count bug the Verifier found (row 27) is the bug of trial 2.
- The home's harness pack gets a local git repository before ticket 10.

## Later, no ticket

Rows 4 (a sentence of the incident did not reach the evidence, Roci's side), 6 (tmux target matched by prefix), 14 (a pause is noticed on the next pass), 15 (a proof's log has no failure reason), 21 (the scorecard does not count Forward-port proofs), 22 (the Forward-port body carries the Hotfix's size), 23 (the loop repeats a waiting ticket's line), 24 (a flaky count understated in a pull request body).
