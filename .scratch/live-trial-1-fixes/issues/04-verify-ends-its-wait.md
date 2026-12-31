# 04: A passed Verification ends the wait it answers

**What to build:** Spec decision 9; row 30. The run waited on the owner over a Verifier finding. The owner dismissed it and the Verification passed: the state said `delivered` and still `waiting: owner`, Autopilot showed the ticket blocked, and Roci kept asking until a tap that carried nothing.

- When a Verification passes, a wait that was about that Verification (a finding sent back, a refusal of the Verifier) is ended and journaled as ended by the Verification. Decide how a wait is known to be about it; do not end a wait the owner still has to answer about something else, which `close_run` protects on purpose.
- The owner's `--dismiss` path ends the wait about the dismissed finding the same way.
- A finished run with a wait that no longer applies does not hide the delivery from the loop: it reports delivered on its next pass.

**Where it is today:** `skills/build/scripts/verifier.py` `settle` (sets status and delivered, never the wait) and the `--dismiss` path; `autopilot/autopilot.py` `watch_one` (the wait is read before `settle_claim`), `watch_question`, `send_turn`; `skills/build/scripts/harness.py` `watcher_state`, `close_run`; `skills/build/scripts/core.py` `release_wait`.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] Dismiss, verify, pass: the state has no wait and the next pass reports delivered, with a test that replays the trial's order of events
- [ ] An owner wait about something else survives a passed Verification
- [ ] No change for a run that never waited
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2
