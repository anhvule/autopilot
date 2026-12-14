# 08: Rejection reasons

**What to build:** The owner can see how much of each reviewer's output is noise. Rejecting a finding now takes a reason (`wrong`, `intentional` or `not-worth-it`) as well as the note, and the scorecard counts them per reviewer. These numbers decide later whether findings need a second opinion before they are filed. No reviewer prompt changes. See review roadmap Q6, and spec stories 45–47.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Rejecting a finding without one of the three reasons is refused, and the note is still required
- [ ] Marking a finding as fixed takes no reason
- [ ] The scorecard counts, per reviewer kind: findings filed, fixed, and rejected by reason
- [ ] An older rejection with no reason reads as unknown, never as zero or as one of the three
- [ ] The scoreboard shows the totals per reviewer, within one harness version
- [ ] The build skill and the run-file reference document the reasons
- [ ] The retro skill says to read the counts and look for a reviewer that is often `wrong`
- [ ] Selftests cover each reason, a missing one, an older record and the totals; `python3 selftest.py` passes; plugin version bumped
