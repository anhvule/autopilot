# 02: The Reproduction is proven against a control ref, and the diff names the Culprit

**What to build:** Spec slice 2, user stories 5, 6.

**Blocked by:** 01

**Status:** needs-triage

- [ ] `prove --reproduction --good <ref>` passes only when the check fails on the deployed ref and passes on the control ref
- [ ] It can be proven in phase 0, before the Diagnosis gate and before any fix exists: today `prove --reproduction` works only after a go, so the result file says `not-verified` at every gate (ticket 01's known limits). After this ticket the result file at the gate says `proven` and `control: passed` when both halves were seen
- [ ] A check that fails on both records "also present"
- [ ] The control ref's log is evidence of that ref and not the run's build fingerprint
- [ ] The Diagnosis names the Culprit with citations, or says the diff did not settle it
- [ ] `python3 selftest.py` is green
