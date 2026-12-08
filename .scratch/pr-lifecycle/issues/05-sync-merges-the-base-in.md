# 05: `harness sync` merges the base in

**What to build:** A run told its base is stale catches up with one command. `harness sync <T>` merges the remote base into the run branch with a merge commit (never a rebase, so the force-push guard is untouched), records the new base, and makes checks, Proofs and the review belong to an older build, so the existing gates make the run redo them; review covers only the delta from the merge. If every conflicted path is a file the run changed, the merge is left in progress for the run to resolve and commit. If any conflicted path is outside the run's changed files, the merge is aborted and the run moves to an owner wait whose reason names those paths, so an Unattended run parks instead of deciding someone else's code. See roadmap capability C and spec stories 28–37.

**Blocked by:** 04 (stale base caught at `done`)

**Status:** ready-for-agent

- [ ] `sync` on a clean, stale run creates a merge commit with the latest remote base and updates the recorded base
- [ ] After `sync`, the earlier checks, Proofs and review read as stale and `done` fails until they are redone
- [ ] Review after `sync` is satisfied by a review covering the merge delta
- [ ] A conflict only in files the run changed leaves the merge in progress and says so
- [ ] A conflict in any other file aborts the merge, leaves the branch as it was and records an owner wait naming the paths
- [ ] `sync` never rebases or force-pushes; the guard's force-push rule is unchanged
- [ ] `sync` refuses on Hotfix and Forward-port branches with a usage error
- [ ] The build skill tells a run to `sync` when `done` reports a stale base
- [ ] Selftests cover clean merge, own-file conflict, other-file conflict and refusal on a Hotfix; `python3 selftest.py` passes; plugin version bumped
