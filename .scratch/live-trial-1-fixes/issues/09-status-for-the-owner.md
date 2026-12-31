# 09: Status says what the owner must run, that a ticket is being verified, and whether a loop runs

**What to build:** Spec decision 9; rows 1, 12, 25 and 28. The Owner channel can only show what `status --json` gives it. Today a blocked ticket carries one line of text, a Verification in flight looks like nothing, and nothing says that no loop is running.

- A ticket that waits on something only the owner's terminal can do carries the command to run, as its own field, beside one sentence of what happened. The Verifier's refusals and its "sent back" give both.
- A blocked ticket's text says what happened and what the tap does, not the last log line. The last line stays available as evidence.
- A ticket whose claim is being verified has a state of its own while the Verifier runs, also when the owner started `harness verify` by hand.
- The status says whether a loop is running, and for a waiting request that it waits for a loop.
- All additive: no new version, no key renamed, a reader that does not know the fields sees nothing it cannot read.

**Where it is today:** `autopilot/autopilot.py` `status_json`, `settle_claim`, `Real.verify`, `looping`, `cmd_start`; `skills/build/scripts/harness.py` `failure_evidence`, `write_needs_you`; `skills/build/scripts/owner_token.py` `tappable`.

**Blocked by:** None

**Status:** ready-for-human (built; the last box needs the overseer and trial 2)

- [x] Each of the four shows in `status --json`, with a test per case
- [x] The version is unchanged and an old reader's fixture still parses
- [x] The trial's three blocked states (cap, port conflict, unapproved config) each give a sentence, and a command where one exists
- [x] `python3 selftest.py` is green
- [x] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

## Decided

- **The fields.** On a ticket: `happened` (one sentence), `command` (what only the owner's terminal can do), `evidence` (the last line of the log at a Retry cap), `verifying` (`{"since": ...}`), and in `question` a `means`: what the tap does and what it does not. On a request: `waits_for_loop`. At the top: `looping`, always there, so that `false` is not mistaken for an Autopilot that does not know the field.
- **"A state of its own" is a field, not a new `status`.** A ticket the owner verifies by hand is blocked and being verified at the same time, and a new status would have hidden the first and its question. An old reader sees the status it knows.
- **A Verifier leaves a note while it works**, `verifying` in the ticket's folder of the Verification store, with its pid and start time, as the loop does with `loop`. Its lock is not asked: trying it could make a Verifier that starts just then fail, and `harness ci-fix` holds it too. A killed Verifier's note counts for nothing.
- **A command is put together from names the harness knows**, never from words a run wrote, because the owner is asked to paste it. An approval and the check after it are one line: `harness approve-config && harness verify <T>`. In a dismissal `<why>` is for the owner to fill in, and with several findings it is about the first.
- **"Sent back" gives both, though nothing waits then.** The ticket is running, and the command dismisses the finding that blocks, if it is wrong. Without such a finding there is no command: the run fixes it. The skill says to go by `status`.
- **The log line leaves `happened`, not `detail`.** At a Retry cap `happened` says `The tests failed 4 times in a row (TEST_FAIL), so the run stopped`, and `evidence` has the line. `detail`, the macOS notice and Tower still quote it. Taking it out of the stored wait was built and taken back: the mark of a question is made from that text, so two caps within one second would have had the same mark, and an answer to the first could have settled the second. Reading it apart also covers the waits that are on record already.
- **A failed or lost ticket has `autopilot reset <T>`.** It waits on the owner's terminal too.
- **Two things a card would have said wrongly, changed in the loop.** A pass that meets the owner's own Verifier at work leaves the ticket alone; before, it called it `not verified`. And when the owner ran the Verifier again and it failed for another reason, `happened` and `command` name the new one, with no second notice.

## Shown by

- `tests/test_standing.py`, committed first and seen to fail; five more cases were added after a review of the diff, and seen to fail too. `RetryCap`, `PortConflict` and `Unapproved` are the trial's three blocked states, each made by the real harness commands. `Verifying` holds a real Verifier open, once started by hand and once by a pass.
- `OldReader` compares with `tests/fixtures/status-json-v1.json`, which 0.7.108 wrote before anything changed: every key and value of it is still there.
- Five tests in `autopilot/selftest.py` that compare a whole answer, or all its keys, got the new fields added.
- The full suite: 2196 tests, OK, on macOS with 4 jobs. No test had to be run again by itself. Version 0.7.109.

## Known limits

- **`detail` can be older than `happened`** after the owner ran the Verifier again by hand: it keeps the notice as it was sent.
- **A forward-port conflict has a command only after "Bring it".** Before that the choice is theirs, through `blocking_question`. The command starts the cherry-pick; resolving and committing it is by hand.
- **`command` has no folder in it.** It runs in the ticket's repo, which the reader has to say.
- **`autopilot reset` refuses while a loop runs**, as before.
- **A ticket adopted by hand (`autopilot adopt`) has no repo in the Ledger**, so nothing says that it is being verified.
- **What Roci shows of this is tickets 10 and 11.**
