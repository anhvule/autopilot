# 09: Verifier replays proofs

**What to build:** The Verifier runs each Proof's recorded command on the PR head. A Proof it cannot replay is Run-attested, shown in the PR, and raises Review depth. Stories 30–31.

**Blocked by:** 06, 08

**Status:** done

- [x] Each Proof method declares whether it replays
- [x] A replayable Proof whose command fails on the PR head fails Verification and names the item
- [x] A forged Proof row for a test that does not exist fails Verification
- [x] Device, tx and live probe Proofs are listed as Run-attested in the Verification and in the PR's `## Proof`
- [x] Any Run-attested item on a Risk area raises Review depth to read the risky files or higher
- [x] Run-attested is added to `CONTEXT.md`
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
