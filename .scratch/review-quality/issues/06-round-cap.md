# 06: Round cap

**What to build:** Review can no longer loop without end. When the third or a later Review round ends with a P1/P2 open, the run waits on the owner, the way it does at a Retry cap. The owner allows one more round, changes the approach, or stops. See review roadmap Q4, and spec stories 20–29.

**Blocked by:** 05 (every required reviewer covers HEAD, which defines a round)

**Status:** ready-for-agent

- [ ] The cap is checked when a round's last required reviewer is recorded
- [ ] Round 3 or later with a P1/P2 open exits 3, sets an owner wait, and adds one Needs-you entry that lists the open findings and the files flagged in more than one round
- [ ] A round that ends clean never triggers the cap, and neither does a P3
- [ ] The cap and `done` use the same rule for which findings block
- [ ] Without the owner's recorded answer, a review at a new commit is refused; clearing the wait does not lift the cap
- [ ] The owner's answer is stored and journaled in their words, and allows exactly one more round
- [ ] That answer is counted on the scorecard and does not lower the Grade
- [ ] An owner `fix` resets the count, and the reset can be called by `harness sync` when PR lifecycle 05 is built
- [ ] An Unattended run parks, and Autopilot shows it as blocked with the reason
- [ ] The build skill describes the cap and drops the "third round" prose
- [ ] Selftests cover the cap, a clean third round, a P3-only round, one more round, a second cap after it, a cleared wait, and a reset by `fix`; `python3 selftest.py` passes; plugin version bumped
