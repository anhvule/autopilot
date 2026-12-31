# 08: The handoff's closing sentence is a claim, not a verdict

**What to build:** Spec decision 10; row 20. With no open items the harness requires the exact sentence "Nothing needs you. Good to ship." Nothing checks it again: in the trial it stood in the handoff through two owner waits, a dismissal and a refusal of the Verifier.

- The required sentence becomes "Nothing needs you from this run. It is claimed done, not yet verified." A handoff with the old sentence still passes for a run that was claimed before this change.
- Nothing this repo prints or sends quotes the handoff as a verdict; the Verification is the verdict.

**Where it is today:** `NOTHING_LINE` in `skills/build/scripts/core.py`; `skills/build/scripts/harness.py` `handoff_problems`, `_remove_cap_line`.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] The done checker and `handoff-check` require the new sentence and still accept the old one in an old run
- [ ] No message of Autopilot says "good to ship" before a Verification passed
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2
