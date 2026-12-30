# 02: The Reproduction is proven against a control ref, and the diff names the Culprit

**What to build:** Spec slice 2, user stories 5, 6.

**Blocked by:** 01

**Status:** needs-triage

- [ ] `prove --reproduction --good <ref>` passes only when the check fails on the deployed ref and passes on the control ref
- [ ] A check that fails on both records "also present"
- [ ] The control ref's log is evidence of that ref and not the run's build fingerprint
- [ ] The Diagnosis names the Culprit with citations, or says the diff did not settle it
- [ ] `python3 selftest.py` is green
