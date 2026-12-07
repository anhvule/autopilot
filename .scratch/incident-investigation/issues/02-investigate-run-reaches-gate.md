# 02: An investigate run reaches the gate with a Diagnosis

**What to build:** The owner starts `/harness:build --investigate <T>` (or `--investigate --adhoc <slug>`) from an Incident. Phase 0 saves the Incident and pasted evidence verbatim to the run's inputs, writes a Diagnosis (cause, cited evidence, Reproduction, deployed sha, one Verdict) and a ticket contract in the run folder. The plan-reviewer reads the Diagnosis cold, then the run waits on the owner: go, redirect or stop. On go the run continues on the normal route, always in the full lane. See ADR 0006.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `init --investigate` starts a run recorded as an investigate run; old run folders without that field still load
- [ ] `--investigate --unattended` is refused with a usage error
- [ ] `--investigate` with neither a ticket id nor `--adhoc` is refused, as today
- [ ] `diagnosis check` exits non-zero when the Diagnosis has no Verdict, more than one, an unknown one, or a claim without a citation to an evidence file or `file:line`
- [ ] `lane` on an investigate run always gives full, whatever the touches
- [ ] The run cannot pass the gate without a recorded plan-reviewer review of the Diagnosis and an owner answer; a redirect is recorded as owner feedback
- [ ] After go, the contract the Diagnosis wrote is the run's contract and the rest of the route is unchanged
- [ ] The build skill text describes phase 0, the gate and the Verdicts
- [ ] Selftests drive a fake Incident to the gate and through go; `python3 selftest.py` is green
