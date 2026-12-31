# 08: The handoff's closing sentence is a claim, not a verdict

**What to build:** Spec decision 10; row 20. With no open items the harness requires the exact sentence "Nothing needs you. Good to ship." Nothing checks it again: in the trial it stood in the handoff through two owner waits, a dismissal and a refusal of the Verifier.

- The required sentence becomes "Nothing needs you from this run. It is claimed done, not yet verified." A handoff with the old sentence still passes for a run that was claimed before this change.
- Nothing this repo prints or sends quotes the handoff as a verdict; the Verification is the verdict.

**Where it is today:** `NOTHING_LINE` in `skills/build/scripts/core.py`; `skills/build/scripts/harness.py` `handoff_problems`, `_remove_cap_line`.

**Blocked by:** None

**Status:** ready-for-human (built; the owner decides on scoring two reviewers again, and the last box needs the overseer and trial 2)

- [x] The done checker and `handoff-check` require the new sentence and still accept the old one in an old run
- [x] No message of Autopilot says "good to ship" before a Verification passed
- [ ] `python3 selftest.py` is green
- [x] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

## Decided

- **An old run is one whose state has `claimed`,** or only `delivered` when it is from before claims. There the old sentence passes `handoff-check` and `done`. A run that has not claimed, or that the Verifier or a CI fix took back, owes the new sentence, also when it was started before this change. The refusal prints it.
- **What the harness writes itself is always the new sentence:** a cleared Retry cap puts it back when no item is left. An item the harness adds replaces either sentence, and a `not-code` handoff with either one still owes the owner's steps.
- **Tower's "PR ready" notice leaves the sentence out,** the old and the new. It was the one place that sent it. The notice comes after the Verification, so "not yet verified" would be untrue there. Needs-you items are sent as before. `autopilot.py` never reads the text of the handoff.
- **`skills/build/references/run-files.md` has the new sentence.** It told every run to write the old one. Nothing else in it changed.
- The two deep dives and `agent-harness-blueprint.md` keep the old sentence: they describe the harnesses this one was made from.

## Shown by

- `ClosingSentence` in `tests/test_harness.py`, one test in `tests/test_investigate.py` and one in `tower/selftest.py`, committed first and seen to fail. The `not-code` one held on the old code for the old sentence; it guards the change.
- The tests that end a run now hand off with the new sentence. Tower's test of the "PR ready" notice expected the old sentence in it; it now has a `[device]` item there.
- The full suite: 2178 tests on macOS with 4 jobs, one failure, the one under Open. No test had to be run again by itself. Version 0.7.109.

## Open

- **`python3 selftest.py` is green:** all but one test. `test_eval.test_saved_scores_match_the_reviewers` fails, because `run-files.md` is part of what `code-reviewer` and `security-reviewer` were scored on. New scores are model runs, and the owner is asked before those: `harness eval --reviewer code-reviewer` and `harness eval --reviewer security-reviewer`. The sentences that tickets 05, 06 and 07 kept for the next scoring can go in just before it.
- **The last box:** the overseer opens the pull request after a review, and trial 2 shows it live.

## Known limits

- **A run that claimed after this change could put the old sentence back** and still pass: the state does not say which version it claimed with. No instruction asks for it.
- **An investigate run that ends without a pull request says "not yet verified" too,** though nothing will verify it: the owner's answer at the gate closes it. The ticket asks for one sentence.
- **The handoff is not rewritten when the Verification passes.** It stays what the run said.
