# 04: More ways to reproduce, the costly ones behind an owner question

**What to build:** Spec slice 4, user stories 9 to 11.

**Blocked by:** 02, 03

**Status:** done

- [x] Conditions and sanitizers run within the caps and stop at the first Reproduction
- [x] Test-only code, a repeat loop and a bisect each wait on the owner with the cost named
- [x] A bisect stops at `bisect_builds` and reports the range left
- [x] The result file lists what was tried
- [x] `python3 selftest.py` is green

## Decided

- **One command makes a try:** `harness try <T> <rung> "<what is tried>"`. The rungs are `steps`, `conditions`, `sanitizers`, `test-only-code` and `repeat`. A try is decided by `--cmd "<the check>"`, which runs on a scratch worktree of the deployed ref as the Reproduction's first half does, or on iOS by `--recorded`, which takes the answer of the last recording check (ticket 03). One recording is one try. `--skip "<why>"` stands for a rung that has nothing to offer.
- **What a try shows:** `reproduced` when the check fails there, `not reproduced` when it passes, and `could not run` with the reason when it is setup, a missing import or 0 tests, as for `prove --reproduction`.
- **What the script holds, and what it does not.** It holds the order, the cap, the stop, the owner's yes and the list. It does not know what a condition or a sanitizer is: the command or the recorded session carries that, and the run says it in the words of the try.
- **In order.** A rung is refused until every rung below it was tried or skipped. A lower rung stays open.
- **Within the caps.** A try of the first three rungs is one call against `[investigate] max_probes`, and the size of its log counts against `token_budget`, in the same counters as the Probes. The try past the cap exits 3 and ends phase 0 as a Probe past it does. After that no rung runs, a costly one included, until a redirect.
- **It stops at the first Reproduction.** After a `reproduced`, every other try is refused, and the refusal names the try and its log. `harness try <T> set-aside "<why>"` says that the failure is not the Incident, and the ladder goes on.
- **The owner is asked by the command itself.** `try test-only-code`, `try repeat` and `bisect` open the owner wait and exit 3. The question holds the cost: for a loop how many runs, for a bisect how many builds over how many commits between which two, and for test-only code what it is and that the Diagnosis would rest on code the release does not have.
- **Their yes is the end of that wait with an Owner token** (`harness owner-token <T> clear`, then `harness wait <T> clear`), as for any other wait. It is for the exact question, so another number of runs asks again, and it lets the step run once. Their no is a redirect or a stop. Asking the same thing twice keeps the question, so an answer on its way still counts.
- **The costly steps do not count against the Probe cap.** What the owner allowed is their limit.
- **A Diagnosis made with test-only code says so:** when the try that reproduced it was on that rung, `harness diagnosis <T> check` wants the words `test-only code` in the Diagnosis.
- **The bisect is `harness bisect <T>`.** It needs the check that passed on the control ref and failed on the deployed ref (`prove --reproduction --good`, ticket 02), and runs that same command. `git rev-list --bisect` picks each commit. It ends with the first bad commit, or after `[investigate] bisect_builds` builds (8; 0 allows none) with the range left: how many commits, between which, and the `git log` line for them.
- **The next bisect goes on from the range left,** on a new yes. No commit is built twice.
- **Two more ways it ends.** A commit the check cannot run on ends it with the range left and the reason. When the control ref is on another branch, the commit where it left is built first: when the check already fails there, the bug is older than the diff of the two refs, and it says so.
- **`verify/tries.jsonl`** holds every row, and is a gate file. `tried` in `result.json` has one line for each, ahead of what `## Tried` of the Diagnosis says. The keys are unchanged. A try made while the gate is open shows there at once.
- **A redirect, or another deployed ref, starts the ladder again.** The rows stay in the file.
- Version 0.7.99.

## What differs

- **The bisect is not the sixth rung.** The spec lists it after the repeat loop. A bisect needs a check that already tells the two refs apart, so it comes after a Reproduction, where the ladder has stopped. It is asked for and capped as the spec says.
- **The run does not type `harness wait <T> owner`.** The spec says the last three each need it. The command opens that wait, so the cost in the question is the script's count and not the run's wording.
- `probes.py`: the cap check is now a function that a Probe and a try both call. A Probe behaves as before.
- CONTEXT.md has Try and Bisect, and the Probe cap says that tries count.
- `references/investigate.md` describes the ladder and the bisect. `run-files.md` does not name `verify/tries.jsonl`, because WORKER.md closes it to this ticket.

## Shown by

- `tests/test_ladder.py`, 36 tests on a real git repo and the real harness; the iOS one uses ticket 03's fake simulator. 35 were committed first and failed because there was no `try` and no `bisect`. One was written after the code: asking again keeps the question.
- Each safety was taken out once in a copy, 35 in all, and a test failed for each. One had no test that told it apart at first, the refusal of `{port}` before a call is counted; `test_refusals` says it now.
- The full suite, `python3 selftest.py --jobs 4`, on macOS: 2014 tests in 63 files, OK, in one run. No test that starts a server failed, so none was run again by itself.

## Known limits

- **No button in Roci.** Before the gate is answered, `status --json` gives no `question` for an investigation (ticket 01), so the owner types their yes in a terminal. The ticket's line there holds the question with its cost. A button would be a change to what Roci shows, so the owner decides.
- **A no has no verb of its own.** It is a redirect or a stop. An unanswered question keeps the run waiting.
- **That a try really had its condition or its sanitizer is the run's word.** The row keeps the command.
- **`reproduced` means that the check failed, not that it is the Incident.** The run reads the log and sets a wrong failure aside. Only on iOS does a script compare the crash.
- **Test-only code has to be in files named like tests,** because only those are carried to the deployed ref. A change to the app's own code cannot be tried by a command. With `--recorded` the run builds the app itself, and what it built is its word.
- A repeat loop needs a command. Its log is the last run's.
- A try's whole log counts against the token budget, whether the run reads it or not.
- A question asked while the gate is open takes the gate's place. The run waits at the gate again afterwards.
- **The bisect needs a command.** A Reproduction that rests on a recording cannot be bisected. The check has to be in ROOT still, as for `--good`.
- A commit the check cannot run on ends the bisect: none is skipped. After a first bad commit was found, another bisect starts from the two refs again.
- The Verifier runs neither the tries nor the bisect again: both are the run's word, as the failure on the deployed ref is.
- `## Culprit` is still checked against the files of the diff between the two refs, not against the commit the bisect named.
- No live run was made: no real agent, simulator, Jira or Roci.
