# 13: Guard denies gate files and owner verbs

**What to build:** The cheap layer. A fallible run is stopped early: the guard refuses Edit and Write to gate files and refuses owner verbs typed by the run. ADR 0007 says this is not the boundary. Story 38.

**Blocked by:** 02

**Status:** ready-for-agent

- [ ] Edit, Write and the common shell redirects to review records, Proof rows, the checks result, the state file and the repo's harness config are refused during a run
- [ ] The harness's own commands can still write them
- [ ] Owner verbs and `owner-token` in a run's Bash are refused
- [ ] A `git push` straight to the base branch is refused
- [ ] The refusal names the command the run should use instead
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
