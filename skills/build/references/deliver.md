# Delivering: route step 9

- Write `task/<T>/pr-body.md`, with the `## Risk` section exactly as `harness risk <T> --undo "<text>"` prints it, then run `harness pr <T> --title "<T>: <title>" --body-file task/<T>/pr-body.md`. The undo text is `revert the PR`, the steps when a revert is not enough, or `one-way — <why>`. A migration, a changed config, or data already written usually needs more than `revert the PR`. The section names each Sensitive path and a `Size:` line. A Sensitive path means Review depth is at least `read the risky files` on a quick run. A one-way change, more than 1,000 counted lines, or a rule this run added to leave files out of the count, makes it `read the diff`. Over that limit, `## Decided for you` says the PR is over 1,000 lines and why the ticket was not split. None of this changes the Lane. A Forward-port body carries the same lines.
- Write `task/<T>/handoff.md`. Quote each `## Removed tests` line and each declared break in it.
- Run `harness done <T>` until it exits 0, then report the PR link and the Needs-you items. Say the run is claimed done, not delivered. Never run `harness verify` or `harness approve-config`: they refuse inside an agent session. An attended run tells the owner to run `harness verify <T>` from their own terminal; for an unattended one, Autopilot does. When `done` prints `RETRO DUE`, add a line suggesting `/harness:retro`.

## Stale base

`done` fetches the base first. It fails with `stale base` when the base has moved and either changed a file this run changed, or no longer merges cleanly. The Verifier asks the same of the PR head, because the base can move after `done`. A Hotfix and its Forward-port are not asked.

- **To catch up:** merge the base into the run's branch, with the `git merge` line `done` prints. Never rebase. In a returned claim, read the paths in `reports/verification.json`, and use `git -C "<ROOT>" fetch <remote> <base>` before `git -C "<ROOT>" merge --no-edit <remote>/<base>`.
- **A conflict in a file this run changed** is yours: resolve it and commit.
- **A conflict in any other file** is the owner's: `git -C "<ROOT>" merge --abort`, then `harness wait <T> owner "base conflict in <files>"`. Never choose a side of somebody else's code.
- **After the merge**, the checks, Proofs and reviews belong to an older build. Run `harness review <T> status` and send each reviewer the range it prints, then `checks`, `prove`, `pr` and `done` again.
- **A base that moved only elsewhere passes.** The PR's `## Notes` then say `Base moved <n> commits, no overlap`, with the count `done` names. Add the line to `pr-body.md` and run `harness pr` again. When the base moves again before the next `done`, the count changes too.
