# 07: Forward-port, a second draft PR onto main

**What to build:** A Hotfix run also carries its fix onto main: a second worktree on main, the fix cherry-picked, the Reproduction proven again there, and a second draft PR. The run is not done until both exist.

**Blocked by:** 01, 06

**Status:** done

`harness forward-port <T>` (`skills/build/scripts/forward_port.py`) cherry-picks onto `<branch_prefix><t>-forward-port` in `.worktrees/<T>-forward-port`; a conflict is aborted and waits on the owner, and any commit made there afterwards is taken as their resolution. `prove --reproduction --forward-port` records in `verify/forward-port.jsonl`; `pr --forward-port` opens the second draft. Only the Reproduction is proven on that tree (no `checks` or review there, no retry caps), and main is read when the worktree is first made. `cleanup` waits for both PRs. The version is `0.7.25`.

- [x] The run state records the Forward-port worktree, branch and PR alongside the Hotfix PR
- [x] A cherry-pick conflict stops the run with an owner wait, never a guessed resolution
- [x] The Reproduction is proven again on the Forward-port tree (fails on main before, passes after); when main never had the bug, that is recorded and disclosed
- [x] `pr --forward-port` opens the second draft PR against main, and both PRs stay drafts
- [x] `done` fails a Hotfix without its Forward-port PR or without the Forward-port Reproduction, and passes with both
- [x] Cleanup removes both worktrees
- [x] Selftests use a fake `gh`; `python3 selftest.py` is green — macOS Python 3.12: 835 passed.
