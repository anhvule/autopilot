# 08: PR watch, notify only

**What to build:** A delivered PR that goes red in CI or conflicts with its base no longer sits unnoticed. On each pass Autopilot reads the health of every delivered, unmerged PR it has a Ledger record for: green, red (with the failing check names) or conflicted. Red or conflicted moves the ticket from delivered to blocked (`CI red: <check>` or `conflicts with <base>`) and notifies once per change of state through the existing notify path and Tower. Green again moves it back to delivered. Merge cleanup is unchanged. Autopilot sends nothing to the run in this ticket. See roadmap capability E step 1 and spec stories 46–50, 59–60.

**Blocked by:** None (can start immediately, once the trigger fires)

**Status:** done

**Trigger:** did not fire. The owner lifted the hold on tickets 08 to 12 on 2026-12-29 without it, so there is no PR and no gap to record. It was to be a delivered PR that sat red or conflicted for more than 24 hours before the owner noticed.

**Decided by the owner, 2026-12-29:** any failed check is red, required or not. Unfinished checks are ignored.

**Settled by the overseer's brief, 2026-12-29:**

- The health is read only after a passing Verification of the current head. The Verifier's own failures keep their reasons and come first. Adopted tickets are not watched, and a merged PR never gets here.
- One notice for each change of state. Other failing names while it stays red change the board only. A first delivery that is already red says both in one notice.
- Pending or unreadable changes nothing. A ticket blocked for red CI does not go back to delivered while no checks are listed, as right after a push.
- A run reopened while its ticket is blocked for CI is never sent `--answered`: the watch asked nothing.
- `pr_health` (`skills/build/scripts/pr_health.py`) is shared with 09 and came before this ticket, with the fake `gh`'s status checks and mergeability.

**What the Ledger keeps, for 10:** `pr_health` on the ticket's record, there only while the PR is red or conflicted.

- `health`: `red` or `conflicted`, as the owner was last told.
- `failing`: the names of the failed checks. They are kept while no checks are listed, also through a conflict, because GitHub runs none on one.
- `reason`: the text on the board.

Any change of Run status drops it, and so does a run that goes back to work. An attempt count that has to outlive that needs a key of its own.

**Choices the brief left open:**

- A ticket blocked by the watch holds no cap slot, unlike any other blocked ticket. Its run is over, and as a delivered ticket it held none. Otherwise one red PR would stop every new ticket in a repo with a cap of 1.
- `detail` stays as the notice was sent, and the board shows `reason`. Tower sends a notice for each new `detail`, so new failing names there would have been a second notice. Tower needed no change, only a test.
- The notices name the head. Tower never sends the same text twice, so without it the same check failing again after a fix would reach nobody there.
- A merged PR whose ticket was blocked by the watch, and whose window is gone, becomes `adopted`, as any other blocked ticket does then. With a window it is cleaned up as before.
- A health read for another head than the verified one, or for a PR that is not open, counts as unreadable.
- A first delivery does not wait for its checks: it is delivered, and a red that comes later is its own notice.
- From #89: the two reasons. Not ported: its code, which was older than the Verifier and told the owner again for each new failing name.

**Known limits:**

- A check that goes red, green and red again on the same head, as after a re-run, is told each time by the macOS notification, but only once by Tower.
- After a push, GitHub may list a quick check before the others. If it passes first, the ticket goes back to delivered, and a later red is a new notice.
- In a repo whose workflows skip some pushes, a red ticket whose new head gets no checks stays blocked until the merge or `autopilot adopt <T>`.
- A red ticket whose PR the owner closes without a merge stays blocked in the same way.
- A base that moves without a conflict is still not noticed: the Verification stands for the head, not for the base.
- Tested on fakes only, not yet on a live PR.

- [x] Autopilot's dependency interface gains a PR-health call; the real one reads status checks and mergeability from `gh`
- [x] The fake `gh` answers status checks and mergeability from its state file
- [x] A red delivered PR moves to blocked with the failing check named, and notifies once
- [x] A conflicted delivered PR moves to blocked with the base named, and notifies once
- [x] Repeated passes in the same state send no further notices
- [x] Green again moves the ticket back to delivered
- [x] A merged PR is cleaned up exactly as before
- [x] PRs without a harness Ledger record are never read
- [x] "PR watch" is added to CONTEXT.md
- [x] Autopilot selftests cover each transition; `python3 selftest.py` passes; plugin version bumped
