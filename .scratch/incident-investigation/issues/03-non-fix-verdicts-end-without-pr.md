# 03: Verdicts other than fix end without a PR

**What to build:** An investigate run whose Verdict is `not-code`, `cannot-reproduce` or `elsewhere` finishes cleanly with a handoff and no PR: steps for the owner (not-code), the evidence so far (cannot-reproduce), or a draft contract for the other repo (elsewhere). For `cannot-reproduce` the owner may still say go, and the run continues with the Reproduction recorded `not-verified` and disclosed.

**Blocked by:** 02

**Status:** done

`done` closes `not-code`, `elsewhere` and a stopped `cannot-reproduce` run without a PR (`diagnosis.ending`), and records `closed_verdict`. An `elsewhere` draft contract is `task/<T>/draft-contract.md`; its `Repo:` line is not compared with this repo, because "several tickets" may be this one. `go` on `cannot-reproduce` needs `contract.md` and records `reproduction: not-verified`; 04 must keep that item from reading as proven. Autopilot only ever sees these as adopted runs, and misses the Verdict if `done` and `cleanup` both happen between two passes. The version is `0.7.21`.

- [x] `done` exits 0 for each non-fix Verdict once the Diagnosis, a handoff and the owner's gate answer exist, and does not ask for a PR
- [x] `done` exits non-zero for a non-fix Verdict missing any of those
- [x] An `elsewhere` handoff carries a draft contract naming the other repo; the run makes no change in this repo
- [x] `cannot-reproduce` plus go continues the run, and the handoff discloses the not-verified Reproduction
- [x] Autopilot status shows these runs as delivered with their Verdict, not failed
- [x] Selftests cover each Verdict; `python3 selftest.py` is green — macOS Python 3.12: 755 passed, 2 failed (`test_ios.OtpTyping` killed-status, `test_plugin_freshness` main-worktree path), as recorded for `main` in 01 and 02.
