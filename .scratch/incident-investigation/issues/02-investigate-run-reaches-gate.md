# 02: An investigate run reaches the gate with a Diagnosis

**What to build:** The owner starts `/harness:build --investigate <T>` (or `--investigate --adhoc <slug>`) from an Incident. Phase 0 saves the Incident and pasted evidence verbatim to the run's inputs, writes a Diagnosis (cause, cited evidence, Reproduction, deployed sha, one Verdict) and a ticket contract in the run folder. The plan-reviewer reads the Diagnosis cold, then the run waits on the owner: go, redirect or stop. On go the run continues on the normal route, always in the full lane. See ADR 0006.

**Blocked by:** None (can start immediately)

**Status:** done

`init --investigate` records `kind: investigate` and sets the lane to full. `skills/build/scripts/diagnosis.py` holds `diagnosis <T> check` and the gate; `owner <T> go|redirect|stop` answers it. The cold read is a review of kind `diagnosis`, bound to the exact `diagnosis.md` and `contract.md`, and `go` also refuses its open P1/P2. `intent`, `pr` and `done` refuse before go and for any Verdict other than `fix`. A redirect is counted on the scorecard without lowering the grade. `Deployed:` is checked for shape only (04 resolves it). A stopped run has no `cleanup` path yet, nor does a non-fix run (03). The version is `0.7.20`.

- [x] `init --investigate` starts a run recorded as an investigate run; old run folders without that field still load
- [x] `--investigate --unattended` is refused with a usage error
- [x] `--investigate` with neither a ticket id nor `--adhoc` is refused, as today
- [x] `diagnosis check` exits non-zero when the Diagnosis has no Verdict, more than one, an unknown one, or a claim without a citation to an evidence file or `file:line`
- [x] `lane` on an investigate run always gives full, whatever the touches
- [x] The run cannot pass the gate without a recorded plan-reviewer review of the Diagnosis and an owner answer; a redirect is recorded as owner feedback
- [x] After go, the contract the Diagnosis wrote is the run's contract and the rest of the route is unchanged
- [x] The build skill text describes phase 0, the gate and the Verdicts
- [x] Selftests drive a fake Incident to the gate and through go; `python3 selftest.py` is green — macOS Python 3.12: 738 passed, 2 failed. Both fail the same way on `main` (`test_ios.OtpTyping` killed-status, `test_plugin_freshness` main-worktree path).
