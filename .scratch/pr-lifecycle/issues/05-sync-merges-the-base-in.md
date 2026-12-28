# 05: `harness sync` merges the base in

**What to build:** A run told its base is stale catches up with one command. `harness sync <T>` merges the remote base into the run branch with a merge commit (never a rebase, so the force-push guard is untouched), records the new base, and makes checks, Proofs and the review belong to an older build, so the existing gates make the run redo them; review covers only the delta from the merge. If every conflicted path is a file the run changed, the merge is left in progress for the run to resolve and commit. If any conflicted path is outside the run's changed files, the merge is aborted and the run moves to an owner wait whose reason names those paths, so an Unattended run parks instead of deciding someone else's code. See roadmap capability C and spec stories 28–37.

**Blocked by:** 04 (stale base caught at `done`)

**Status:** done

**Decided by the owner, 2026-12-28.** The ticket is older than the Verifier, Owner tokens, the typed run state and Review rounds.

- A sync never resets the Review round count, whatever the review-quality spec said: a run could sync its way out of a round cap. Reviewing a merge commit that `sync` made with no conflict adds no round. A merge the run resolved, or made by hand, counts like any commit.
- `sync` merges nothing while the run waits (on the owner or on a clarify answer) or a round cap or Retry cap is open.
- A conflict in a file the run did not change is answered with the existing `clear` Owner token, after the owner settled it on the base. The run then syncs again. The answer never lets the run choose a side: a conflict that is still there waits again.
- After a sync each reviewer reads on from the commit it last covered, so its range holds what the base brought in. No reviewer file changed.

**Choices the ticket left open:**

- The recorded base moves to the merged commit. The earlier bases are kept (`base_was`), so a review chain that started at one still has no gap. A reviewer that has not reviewed yet starts at the new base and reads the run's change alone.
- A conflict in another file is found by the trial merge, so no merge is started and there is nothing to abort.
- After a conflict the run resolved, the run commits with git. The next `checks`, `prove`, `review`, `risk`, `pr`, `done` or `sync` records the new base (`sync_base` holds it until then). An aborted merge records nothing.
- `sync` on a run that merged the base by hand merges nothing and records the base that merge brought in. A run that never calls `sync` after a merge by hand still delivers, with 04's known limit.
- "Stale" needs no code: the merge changes the tree, so the Build fingerprint and the review chain already make `done` ask again.
- `sync` also works when the base moved only elsewhere, and refuses a worktree with uncommitted changes.
- From #87 (`09947cb`): the flow and its four tests. Not ported: clearing the base-conflict wait without a token, and the reset.

**Known limits:**

- The range a reviewer reads after a sync includes the base's own commits, which can be large on a busy base. A finding there is pre-existing only if the reviewer says so.
- A merge `sync` made cleanly is free of a round by its commit id. Nothing checks that its tree is what git alone would merge; the run cannot change that commit without changing its id, and then it counts.
- The guard does not refuse `git rebase` in a run's worktree, before or after this ticket. `sync` never runs one.
- `sync` does not look at the run's status, so a run that already claimed done can sync. Its claim is then about an older head, and the Verifier asks for the PR head as always.
- A base that moves while the Verifier works, or after delivery, is still not noticed (08).

- [x] `sync` on a clean, stale run creates a merge commit with the latest remote base and updates the recorded base
- [x] After `sync`, the earlier checks, Proofs and review read as stale and `done` fails until they are redone
- [x] Review after `sync` is satisfied by a review covering the merge delta
- [x] A conflict only in files the run changed leaves the merge in progress and says so
- [x] A conflict in any other file aborts the merge, leaves the branch as it was and records an owner wait naming the paths
- [x] `sync` never rebases or force-pushes; the guard's force-push rule is unchanged
- [x] `sync` refuses on Hotfix and Forward-port branches with a usage error
- [x] The build skill tells a run to `sync` when `done` reports a stale base
- [x] Selftests cover clean merge, own-file conflict, other-file conflict and refusal on a Hotfix; `python3 selftest.py` passes; plugin version bumped
