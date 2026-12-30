# 01: Autopilot starts an investigate run from evidence and reports its result

**What to build:** Spec slice 1, user stories 1 to 4.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] `autopilot start <T> --investigate --evidence <dir>` starts the run; the Owner's edit and every other start check still apply
- [ ] The evidence is in `inputs.md` and `evidence/` verbatim
- [ ] `status --json` shows the gate, the Verdict and the result file's path as new optional keys; the interface version is unchanged, and a ticket that is not an investigate run has the same answer as before
- [ ] `autopilot answer` with go, redirect or stop settles the Diagnosis gate
- [ ] A stop at the gate ends the run as delivered with its Verdict and no PR
- [ ] `--investigate --unattended` is still refused
- [ ] `python3 selftest.py` is green
