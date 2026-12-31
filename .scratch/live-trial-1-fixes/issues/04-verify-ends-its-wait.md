# 04: A passed Verification ends the wait it answers

**What to build:** Spec decision 9; row 30. The run waited on the owner over a Verifier finding. The owner dismissed it and the Verification passed: the state said `delivered` and still `waiting: owner`, Autopilot showed the ticket blocked, and Roci kept asking until a tap that carried nothing.

- When a Verification passes, a wait that was about that Verification (a finding sent back, a refusal of the Verifier) is ended and journaled as ended by the Verification. Decide how a wait is known to be about it; do not end a wait the owner still has to answer about something else, which `close_run` protects on purpose.
- The owner's `--dismiss` path ends the wait about the dismissed finding the same way.
- A finished run with a wait that no longer applies does not hide the delivery from the loop: it reports delivered on its next pass.

**Where it is today:** `skills/build/scripts/verifier.py` `settle` (sets status and delivered, never the wait) and the `--dismiss` path; `autopilot/autopilot.py` `watch_one` (the wait is read before `settle_claim`), `watch_question`, `send_turn`; `skills/build/scripts/harness.py` `watcher_state`, `close_run`; `skills/build/scripts/core.py` `release_wait`.

**Blocked by:** None

**Status:** ready-for-human (built; the last box needs the overseer and trial 2)

- [x] Dismiss, verify, pass: the state has no wait and the next pass reports delivered, with a test that replays the trial's order of events
- [x] An owner wait about something else survives a passed Verification
- [x] No change for a run that never waited
- [x] `python3 selftest.py` is green
- [x] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

## Decided

- **How a wait is known to be about the Verification: how its reason starts.** With a finding's id (`V2-F1 is wrong: …`, the form `after-pr.md` already told a run to write), with the Verifier's name (`Verifier: approve the contract`), or with `base conflict in `, which `harness sync` writes for a Stale base. A reason that only mentions a finding further on is not one. Where it is unclear the wait stays: one tap too many costs less than a lost question. No state key was added, so runs that wait today are covered.
- **A pass ends it** in `verifier.settle`, after the status is set. The journal says `the Verification of <head> passed and ended the wait on the owner: <reason>`, and `verify` prints `WAIT ENDED`. The Verifier's own round cap was lifted by a pass before, and still is.
- **`--dismiss` ends the wait about that finding, also when the check then fails or cannot run**: the owner has answered it. In the trial the second verify failed for another reason, and the run would have gone on from there. A wait that names two findings ends when neither is open.
- **It ends after the check, not before.** Autopilot tells a run whose wait is over to go on, and a run that claims again while the Verifier works would make its result not count.
- **An open Retry cap becomes the wait again**, as after any other answer (`core.wait_ended`).
- **`state --json` shows no such wait for a run that is delivered**, so a run an older version left like the trial's reports delivered on the next pass too. `state.yaml` keeps it. Autopilot itself did not change: it still calls a ticket delivered only from the stored Verification.

## Shown by

- `EndsItsWait` in `tests/test_verifier_reviews.py` and `AnsweredFinding` in `autopilot/selftest.py`, committed first and seen to fail. The second replays the trial's order: sent back, the wait, a pass that shows it blocked, the dismissal, a Verification that passes, and the next pass that reports it delivered.
- The full suite: 2089 tests, OK, on macOS with 4 jobs. Version 0.7.105.
- Open: the last box. The overseer opens the pull request after a review, and trial 2 shows it live.

## Known limits

- **The words of the trial's own wait are not in the findings**, so the replay uses the form `after-pr.md` teaches. A run that opens with other words, as in `Please dismiss V2-F1`, still needs the tap. `after-pr.md` now says why the start matters.
- **A question that starts with a finding's id and asks something else** ends with the pass. `after-pr.md` tells the run never to write one.
