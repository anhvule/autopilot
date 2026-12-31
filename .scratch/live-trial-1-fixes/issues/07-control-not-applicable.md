# 07: The result says when the control is not applicable

**What to build:** Spec decision 8; row 9. The control is "passed" whenever the command passes on the Control ref. In the trial that release did not have the screen the bug is in, and the card said the bug "is not there".

- The harness proposes "not applicable" when the files the Diagnosis names for the Culprit do not exist at the Control ref; the run states the reason in one sentence, and the diagnosis review reads it.
- The Result file's `control` then carries the new value and the reason. Nothing else in the file changes shape.
- A control that is not applicable is neither a pass nor "also present": the Diagnosis and the handoff say nothing was compared.
- Order: roci's core reads the value first (its ticket `.scratch/bug/issues/12`). Do not merge this before that is on its `main`.

**Where it is today:** `skills/build/scripts/control_ref.py` (sets passed when the command passes on the good ref); `skills/build/scripts/diagnosis.py` `result`.

**Blocked by:** roci `.scratch/bug/issues/12`

**Status:** ready-for-agent

- [ ] A Control ref without the Culprit's files gives `control` not applicable with a reason, tested
- [ ] A Control ref that has them behaves as before
- [ ] The Result file stays readable by a reader that knows only the old values, or the ticket says what such a reader shows
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2
