# 07: Forward-port, a second draft PR onto main

**What to build:** A Hotfix run also carries its fix onto main: a second worktree on main, the fix cherry-picked, the Reproduction proven again there, and a second draft PR. The run is not done until both exist.

**Blocked by:** 01, 06

**Status:** ready-for-agent

- [ ] The run state records the Forward-port worktree, branch and PR alongside the Hotfix PR
- [ ] A cherry-pick conflict stops the run with an owner wait, never a guessed resolution
- [ ] The Reproduction is proven again on the Forward-port tree (fails on main before, passes after); when main never had the bug, that is recorded and disclosed
- [ ] `pr --forward-port` opens the second draft PR against main, and both PRs stay drafts
- [ ] `done` fails a Hotfix without its Forward-port PR or without the Forward-port Reproduction, and passes with both
- [ ] Cleanup removes both worktrees
- [ ] Selftests use a fake `gh`; `python3 selftest.py` is green
