# 04: Stale base caught at `done`

**What to build:** A run that waited hours on the owner can no longer deliver a PR proven against code that has since changed under it. `done` fetches the remote base and fails with `stale base` when it is a Stale base: the new base commits touch files the run changed, or a trial merge is not clean. The failure names the overlapping files or the conflicting paths. A base that moved only elsewhere passes, but the PR's `## Notes` must then say `Base moved <n> commits, no overlap`. This ticket only detects; catching up is ticket 05. See roadmap capability C and spec stories 24–27.

**Blocked by:** 01 (changed-files query and a PR-body checker that reads the Run)

**Status:** ready-for-agent

- [ ] `done` fetches the remote base before its gates
- [ ] New base commits that touch a file the run changed fail `done`, naming the files
- [ ] A base whose trial merge conflicts fails `done`, naming the paths, and leaves the worktree untouched
- [ ] A base that moved with no overlap passes only when `## Notes` carries the `Base moved <n> commits, no overlap` line with the right count
- [ ] A base that did not move needs no Notes line
- [ ] Hotfix and Forward-port runs are not subject to this gate
- [ ] "Stale base" is added to CONTEXT.md
- [ ] Selftests push commits to the fixture's bare origin after `init` for the overlap, elsewhere and conflict cases; `python3 selftest.py` passes; plugin version bumped
