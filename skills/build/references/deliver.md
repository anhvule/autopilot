# Delivering: route step 9

- Write `task/<T>/pr-body.md`, with the `## Risk` section exactly as `harness risk <T> --undo "<text>"` prints it, then run `harness pr <T> --title "<T>: <title>" --body-file task/<T>/pr-body.md`. The undo text is `revert the PR`, the steps when a revert is not enough, or `one-way — <why>`. A migration, a changed config, or data already written usually needs more than `revert the PR`. The section names each Sensitive path and a `Size:` line. A Sensitive path means Review depth is at least `read the risky files` on a quick run. A one-way change, more than 1,000 counted lines, or a rule this run added to leave files out of the count, makes it `read the diff`. Over that limit, `## Decided for you` says the PR is over 1,000 lines and why the ticket was not split. None of this changes the Lane. A Forward-port body carries the same lines.
- Write `task/<T>/handoff.md`. Quote each `## Removed tests` line and each declared break in it.
- Run `harness done <T>` until it exits 0, then report the PR link and the Needs-you items. Say the run is claimed done, not delivered. Never run `harness verify` or `harness approve-config`: they refuse inside an agent session. An attended run tells the owner to run `harness verify <T>` from their own terminal; for an unattended one, Autopilot does. When `done` prints `RETRO DUE`, add a line suggesting `/harness:retro`.

## Docs pass

Only in a repo whose config has `[docs] watch`, a table of `"<code glob>" = "<doc path>"`. When the run changed a file a glob matches, its doc has to change in the same PR. `harness pr`, `done` and the Verifier refuse otherwise.

- **Update the doc** when what it says is no longer true or no longer complete. Deleting it is not updating it.
- **Otherwise waive it** under the PR's `## Notes`, one line for each doc: `Docs: none needed for <doc path> — <reason>` (`-` works for `—`). The reason is words the owner can judge. The refusal prints the line to fill in. A line inside an HTML comment does not count. `<!--` in a code span or a fence opens none; where the Markdown is not plain (a fence deep in a list, a span over two lines, HTML), it is taken for a comment.
- **Changed files** are measured from the merge base, so what a `sync` brought in does not count. A doc that its own glob matches does not set off its rule.
- **The Verifier** reads the rules from the config on the base, the diff from the PR head and the lines from the PR body. A change to the main checkout's config does not get past it.
- **A Hotfix** follows the rule. Its Forward-port's body is not asked.

## Stale base

`done` fetches the base first. It fails with `stale base` when the base has moved and either changed a file this run changed, or no longer merges cleanly. The Verifier asks the same of the PR head, because the base can move after `done`. A Hotfix and its Forward-port are not asked.

- **To catch up:** run `harness sync <T>`. It fetches the base, merges it into the run's branch and records it as the run's base. Never rebase, and never merge by hand. It works the same on a returned claim. Commit your work first: it refuses a worktree with uncommitted changes.
- **A conflict in a file this run changed** is yours. `sync` exits 1 and leaves the merge in progress: resolve the files it names, `git add` them and `git commit --no-edit`. The next harness command records the new base.
- **A conflict in any other file** is the owner's. `sync` merges nothing, records an owner wait that names the paths, and exits 3. The owner settles it on the base and answers with `harness owner-token <T> clear "<their words>"`, then `harness wait <T> clear`. Then run `sync` again. Never choose a side of somebody else's code, whatever the answer says.
- **While the run waits, or a round cap or Retry cap is open**, `sync` merges nothing and exits 3. Get the answer first.
- **After the merge**, the checks, Proofs and reviews belong to an older build. Run `harness review <T> status` and send each reviewer the range it prints, then `checks`, `prove`, `pr` and `done` again. A reviewer that already reviewed reads on from its last commit, so its range holds what the base brought. One that has not reviewed yet starts at the new base.
- **Rounds:** a sync never resets the round count. Reviewing a merge `sync` made with no conflict is no Review round. A merge you resolved is one, like any other commit.
- **A Hotfix and its Forward-port** keep their own base: `sync` refuses them.
- **A base that moved only elsewhere passes.** The PR's `## Notes` then say `Base moved <n> commits, no overlap`, with the count `done` names. Add the line to `pr-body.md` and run `harness pr` again. When the base moves again before the next `done`, the count changes too.
