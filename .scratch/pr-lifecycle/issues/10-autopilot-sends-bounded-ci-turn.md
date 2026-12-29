# 10: Autopilot sends a bounded `--ci` turn

**What to build:** Mechanical failures on delivered PRs get fixed without the owner, but never in a loop. When a ticket is blocked for red CI or a conflict and its terminal is idle, Autopilot sends `/harness:build <T> --ci` and counts the attempt in the Ledger for that PR. After two attempts without green it sends nothing more and the ticket stays blocked for the owner. Autopilot never marks the PR ready and never merges. See roadmap capability E step 2 and spec stories 51–52, 58, 60.

**Blocked by:** 08 (PR watch, notify only), 09 (the `--ci` build mode)

**Status:** done

**Trigger:** did not fire. The owner lifted the hold on tickets 08 to 12 on 2026-12-29 without it, so there is no PR and no gap to record.

**Settled by the overseer's brief, 2026-12-29:**

- The command is `/harness:build <T> --unattended --ci`. It goes to an idle window only. A busy, missing or dead one costs no attempt.
- Two attempts for each PR without green in between. The count is saved before the command is typed. Green clears it, and so does the end of the ticket.
- A turn that changed nothing counts. Pending after a restart of CI is no failure and sends nothing.
- A wait on the owner of a run that has already claimed done is told, and nothing is sent while it waits.
- Four holes in 09 are closed here: see "In `ci-fix`".

**What the Ledger keeps on a ticket:**

- `ci_turns`, from the first turn until green: `pr`, `sent` (how many), `head`, `health` and `detail` of the last one, `checks` (whether that PR has any), and `told` once the owner knows that it is theirs.
- `asks`: what a finished run waits on the owner for, while it does.

**In `ci-fix`:**

- It holds the Verifier's lock from before it reads the claim until it has changed it. So it is refused while a Verifier works on the claim, plain and with `--rerun`, and no Verifier starts in between. The other way, `settle` counting the return, would have had to undo what the run did meanwhile.
- `done` with no new commit still delivers on the old Verification. Autopilot knows the head it sent the turn for, so the ticket goes back to blocked with the old reason, also while GitHub says pending or cannot be read. It is not called delivered, the owner is told nothing twice, and the attempt is spent.
- `--log-line` is a whole line of the log, at least 15 characters. The job, step and time that `gh` puts before it, and colours, are left out of the comparison.
- `claimed` and `delivered` are cleared when the run is reopened. The scoreboard and the retro leave such a run out until it claims done again, as after a return by the Verifier. One older test now claims done first.

**Choices the brief left open:**

- A red PR is sent only when every check has ended (`running` in `pr_health`). The others may fail too, and GitHub gives no log before a workflow ends. A cancelled check has ended. A conflict waits for no check.
- The first turn goes out in the pass that finds the PR red. The owner still gets 08's notice then.
- When the second turn ends in a new red head, the notice of that and "yours now" are one.
- "Yours now" waits while the window is busy: the run may still be at its second turn. A window that is gone ends it.
- A push whose checks are not listed yet clears no count in a repo that has checks.
- A finished run that waits comes before the Verifier and the PR watch. A claim that is not verified yet is verified after the answer.
- After the answer the watch goes on: the next turn if one is left, else "yours now". `--answered` is not typed to a finished run, because that would be a turn nobody counts.
- Such a wait holds no cap slot, as the delivered ticket held none.
- The run's state is read again just before a turn is sent. A stopped run gets none.

**Older assertions that changed**, because 08 sent nothing and now a turn is sent: four tests of the PR watch expect the command as well, and two no longer rest on nothing being sent. Their other assertions stand.

**Known limits:**

- A turn is counted when it is typed. An agent that never reads it has used it up.
- Tickets blocked by the PR watch hold no cap slot, so runs that turns put back to work can go over the caps, as after an owner's `--fix`.
- A Verifier that starts in the seconds `ci-fix` works is refused. After `--rerun` on a claim nobody has verified yet, Autopilot then shows the ticket as blocked, and the owner runs `harness verify <T>`. A turn from Autopilot cannot get there: its PR is verified.
- A check that waits for a person, such as a deployment approval, counts as running, so a red PR beside it is sent nothing. The owner was told that it is red.
- A PR the owner has marked ready gets turns too, and `done` then refuses it (from 09).
- A run that reopened its PR and then stops with an idle window stays running, as any run does.
- Tower sends no text twice. It hears of the same check failing again on the same head only through the next notice that differs.
- Tested on fakes, and in `tests/test_ci_fix.py` with Autopilot's passes over a real harness run in a throwaway repo. Not yet on a live PR.

- [x] A blocked-for-CI or blocked-for-conflict ticket with an idle terminal gets one `--ci` send per pass at most
- [x] Nothing is sent while the terminal is busy
- [x] The attempt count is kept in the Ledger per PR and survives an Autopilot restart
- [x] After two attempts without green, nothing more is sent and the owner is notified once that it is theirs
- [x] Green after a `--ci` turn returns the ticket to delivered and clears the count
- [x] Autopilot selftests cover the send, the busy terminal, the limit and recovery; `python3 selftest.py` passes; plugin version bumped
