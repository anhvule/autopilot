# 04: Full eval set and baseline

**What to build:** Today's two reviewers have a score on 10 cases, so every later prompt or model change can be compared with it. The set grows to 7 planted bugs and 3 clean diffs. No reviewer prompt changes here. See review roadmap Q6, and spec stories 7, 8 and 17–19.

**Blocked by:** 03 (an eval command scores a reviewer)

**Status:** ready-for-human (built and scored; the PR has to list the misses)

**Scored on 2026-12-29** through [live-proving 02](../../live-proving/issues/02-reviewer-baseline-scores.md), on the 14 cases the set has now: `code-reviewer` 10 of 11 bugs caught and 1 false alarm on the 3 clean cases, `fresh-eyes-reviewer` 10 of 11 and none. Both missed `old-bug`, which ticket 07 added; the false alarm is `clean-comment`. The owner agreed to the 42 runs first. The last box stays open until that PR lists the misses.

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
- [x] The owner is asked before the baseline runs, with the number of reviewer runs it will take
- [x] `code-reviewer` and `fresh-eyes-reviewer` are both scored on all 10 cases, and the scores are committed
- [ ] The PR lists what each reviewer missed and each false alarm, and changes no prompt to fix them
- [x] The docs say that plan and design reviewers are not scored, and that planted bugs are easier than real ones
- [x] The retro skill says to add a scrubbed case when an Escape's layer is `review`
- [x] `python3 selftest.py` passes; plugin version bumped
