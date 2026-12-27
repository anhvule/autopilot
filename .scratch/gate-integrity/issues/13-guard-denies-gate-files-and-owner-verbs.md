# 13: Guard denies gate files and owner verbs

**What to build:** The cheap layer. A fallible run is stopped early: the guard refuses Edit and Write to gate files and refuses owner verbs typed by the run. ADR 0007 says this is not the boundary. Story 38.

**Blocked by:** 02

**Status:** done

**Decided by the owner, 2026-12-27:**

- A ticket that is meant to change the config edits the run's own copy in the worktree, and only when its contract lists `.harness/config.toml` under `## Touches`. That contract is on the base or approved by the owner. The main checkout's copy is always refused during a run. In a Team repo the change goes under Needs you.
- An owner verb is refused unless an unused Owner token for that verb and ticket is waiting. This keeps 11's rule that the owner mints and the run applies. `owner-token`, the two approvals and `verify --dismiss` are always refused.

- [x] Edit, Write and the common shell redirects to review records, Proof rows, the checks result, the state file and the repo's harness config are refused during a run
- [x] The harness's own commands can still write them
- [x] Owner verbs and `owner-token` in a run's Bash are refused
- [x] A `git push` straight to the base branch is refused
- [x] The refusal names the command the run should use instead
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
