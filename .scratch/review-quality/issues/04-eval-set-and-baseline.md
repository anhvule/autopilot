# 04: Full eval set and baseline

**What to build:** Today's two reviewers have a score on 10 cases, so every later prompt or model change can be compared with it. The set grows to 7 planted bugs and 3 clean diffs. No reviewer prompt changes here. See review roadmap Q6, and spec stories 7, 8 and 17–19.

**Blocked by:** 03 (an eval command scores a reviewer)

**Status:** ready-for-human (built; not scored)

**Missing (checked 2026-12-28):** the baseline. No reviewer has ever been scored, and there is no `evals/scores.json`. The owner closed gate-integrity 16 without the scores on 2026-12-28; its handoff has the three commands.

Planted bugs. The first six are real JAC-6 findings from the testing and run gap documents, rebuilt as small made-up code:

1. A hint that tells the user to type an amount in a way that saves 100× the value (from ticket 03)
2. A store path that breaks on encoded characters
3. A date that goes stale after midnight
4. Digits in another script that parse wrongly
5. An amount that is rounded again on every edit
6. A test that passes even when the code is wrong
7. A caller the diff did not update

- [x] The set holds these 7 bugs and 3 clean diffs, one bug per case
- [x] The clean diffs include one that looks risky but is right, so that flagging everything scores badly
- [x] Each planted bug is shown to be real: the case says which input gives which wrong result
- [x] Cases hold no user name, home path, token or private repo code, and a selftest checks for them
- [ ] The owner is asked before the baseline runs, with the number of reviewer runs it will take
- [ ] `code-reviewer` and `fresh-eyes-reviewer` are both scored on all 10 cases, and the scores are committed
- [ ] The PR lists what each reviewer missed and each false alarm, and changes no prompt to fix them
- [x] The docs say that plan and design reviewers are not scored, and that planted bugs are easier than real ones
- [x] The retro skill says to add a scrubbed case when an Escape's layer is `review`
- [x] `python3 selftest.py` passes; plugin version bumped
