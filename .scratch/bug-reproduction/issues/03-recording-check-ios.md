# 03: On iOS a script checks a crash's recording against the Incident

**What to build:** Spec slice 3, user stories 7, 8.

**Blocked by:** 01

**Status:** needs-triage

- [ ] A crash log inside the recording with matching frames passes
- [ ] One outside the recording, or with other frames, does not; other frames are reported as a different Incident
- [ ] The Proof is listed as vouched by the run, with the script's output
- [ ] `python3 selftest.py` is green
