# 03: Verdicts other than fix end without a PR

**What to build:** An investigate run whose Verdict is `not-code`, `cannot-reproduce` or `elsewhere` finishes cleanly with a handoff and no PR: steps for the owner (not-code), the evidence so far (cannot-reproduce), or a draft contract for the other repo (elsewhere). For `cannot-reproduce` the owner may still say go, and the run continues with the Reproduction recorded `not-verified` and disclosed.

**Blocked by:** 02

**Status:** ready-for-agent

- [ ] `done` exits 0 for each non-fix Verdict once the Diagnosis, a handoff and the owner's gate answer exist, and does not ask for a PR
- [ ] `done` exits non-zero for a non-fix Verdict missing any of those
- [ ] An `elsewhere` handoff carries a draft contract naming the other repo; the run makes no change in this repo
- [ ] `cannot-reproduce` plus go continues the run, and the handoff discloses the not-verified Reproduction
- [ ] Autopilot status shows these runs as delivered with their Verdict, not failed
- [ ] Selftests cover each Verdict; `python3 selftest.py` is green
