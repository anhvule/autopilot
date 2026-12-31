# 07: The result says when the control is not applicable

**What to build:** Spec decision 8; row 9. The control is "passed" whenever the command passes on the Control ref. In the trial that release did not have the screen the bug is in, and the card said the bug "is not there".

- The harness proposes "not applicable" when the files the Diagnosis names for the Culprit do not exist at the Control ref; the run states the reason in one sentence, and the diagnosis review reads it.
- The Result file's `control` then carries the new value and the reason. Nothing else in the file changes shape.
- A control that is not applicable is neither a pass nor "also present": the Diagnosis and the handoff say nothing was compared.
- Order: roci's core reads the value first (its ticket `.scratch/bug/issues/12`). Do not merge this before that is on its `main`.

**Where it is today:** `skills/build/scripts/control_ref.py` (sets passed when the command passes on the good ref); `skills/build/scripts/diagnosis.py` `result`.

**Blocked by:** roci `.scratch/bug/issues/12`

**Status:** ready-for-human (built; the last box needs the overseer and trial 2)

- [x] A Control ref without the Culprit's files gives `control` not applicable with a reason, tested
- [x] A Control ref that has them behaves as before
- [x] The Result file stays readable by a reader that knows only the old values, or the ticket says what such a reader shows
- [x] `python3 selftest.py` is green
- [x] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

## Decided

- **The value is `"control": "not-applicable"`, the reason is `control_reason`,** the words roci's core reads (its ticket 12, on its `main` as 5c232bc). The key is there only beside that value. Every other result file has the same seven keys as before.
- **The harness proposes it in `harness diagnosis <T> check`:** the check ran on the Control ref, and that commit has none of the files `## Culprit` cites with a `path:line`. The run answers on one line of the Diagnosis: `Control: not applicable, <why>`, or `Control: applicable, <why>`. The check refuses a Diagnosis without the line, and the cold read covers it as it covers the rest of the file.
- **The run may say no to the proposal.** A renamed file, or a bug that came with a new file of an old feature, looks the same to the script, and there the pass on the Control ref does mean something. The ticket says "proposes", so the run decides, and the plan-reviewer reads why.
- **Until the run has answered, the result file says `not-applicable`** with the missing files as the reason. The gate can write it before the check passes, and "passed" is the word that must not be there.
- **With only some of the files missing** nobody asks, and the run may still write the first line: a new screen is often cited together with the old file that opens it. With all of them there the line is refused, and the result is as before.
- **It holds whatever the check did on that ref:** passed, failed ("also present" is then not in `notes`), or could not load. A Control ref the check never ran on stays `not-run`.
- **The handoff says it on one line**, `The control is not applicable, nothing was compared: <why>`. `handoff-check` and `done` ask for it, also in a run that ends without a pull request.
- **`reproduction` did not change.** After a pass on such a ref it is still `proven`: the check failed on the deployed ref. Roci's own scenario has the two together. The fix owes the Reproduction on its own tree as always.

**A reader that knows only the old values:** the file is the same JSON with the same keys. Roci's core from before its ticket 12 refused a control word it did not know and parked the investigation, so this may not land before that is on roci's `main`. It is. The core of today shows it with the reason. A home whose adapter copies only the keys it knows drops the reason, and the card then says that none was given.

## Shown by

- `NotApplicable` in `tests/test_control_ref.py`, 13 tests on a real git repo. They were committed first. Ten were seen to fail; three hold what was true before: a Control ref the check never ran on, a run that says the ref is applicable, and the cold read that covers the line.
- The full suite: 2171 tests, OK, on macOS with 4 jobs. No test had to be run again by itself. Version 0.7.108.
- Open: the last box. The overseer opens the pull request after a review, and trial 2 shows it live.

## Known limits

- **It goes by files, not by features.** A feature added inside a file the Control ref already has is not proposed, and the run cannot say it either when every cited file is there. The Control ref is then "passed" as before.
- **No cited file, no proposal:** a Culprit that is only a PR number, or "The diff did not settle it", names none.
- **"Applicable" is the run's word,** checked by the cold read only. The Verifier does not look at the Control ref.
- **A run that was already answered at the gate** on an older version, and that ends without a pull request, is asked for the line by `done` when it fits, and then needs the gate again.
- **`skills/build/references/run-files.md` does not list the `Control:` line** of `diagnosis.md`. Nothing there is untrue, and a change puts the Reviewer scores out of date; add it with the next `harness eval`. `investigate.md` has it.
