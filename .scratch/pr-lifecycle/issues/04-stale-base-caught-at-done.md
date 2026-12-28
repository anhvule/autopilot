# 04: Stale base caught at `done`

**What to build:** A run that waited hours on the owner can no longer deliver a PR proven against code that has since changed under it. `done` fetches the remote base and fails with `stale base` when it is a Stale base: the new base commits touch files the run changed, or a trial merge is not clean. The failure names the overlapping files or the conflicting paths. A base that moved only elsewhere passes, but the PR's `## Notes` must then say `Base moved <n> commits, no overlap`. This ticket only detects; catching up is ticket 05. See roadmap capability C and spec stories 24–27.

**Blocked by:** 01 (changed-files query and a PR-body checker that reads the Run)

**Status:** done

**Decided by the owner, 2026-12-28.** The ticket is older than the Verifier (gate-integrity 08–26).

- `harness verify` refuses a Stale base too, because only it decides delivery and the base can move after `done`.
- That return goes to the run and counts as no Review round.
- The Verifier stops there: no check, Proof or reviewer runs.
- Until 05 adds `harness sync`, the run merges the base by hand, never with a rebase. A conflict in a file it did not change waits on the owner.

**Choices the ticket left open:**

- Only `done` checks the count in `## Notes`. The base may move again before the Verifier runs, so that keeps its own count in the Verification (`base_moved`).
- "Touch" means the new commits together change the file. A change that was also reverted does not count.
- The Verifier decides what is a Hotfix from the PR: a `hotfix/<T>` branch that targets another branch than the base.
- A Stale base is not an Overstatement, and `harness ci` does not look for one.
- PRs #86, #87 and #88 held 03–07 and were merged into each other's branches, never into `main`. This ticket took its detection from #87. Its `sync` is still only there.

**Known limits:** a base that moves while the Verifier works, or after delivery, is not noticed (08 is for that). After a merge by hand the recorded `base_sha` stays the old one until 05: `done` then counts tests against the older base, and the Verifier against the right one.

- [x] `done` fetches the remote base before its gates
- [x] New base commits that touch a file the run changed fail `done`, naming the files
- [x] A base whose trial merge conflicts fails `done`, naming the paths, and leaves the worktree untouched
- [x] A base that moved with no overlap passes only when `## Notes` carries the `Base moved <n> commits, no overlap` line with the right count
- [x] A base that did not move needs no Notes line
- [x] Hotfix and Forward-port runs are not subject to this gate
- [x] "Stale base" is added to CONTEXT.md
- [x] Selftests push commits to the fixture's bare origin after `init` for the overlap, elsewhere and conflict cases; `python3 selftest.py` passes; plugin version bumped
