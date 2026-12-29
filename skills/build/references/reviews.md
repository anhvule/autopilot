# Reviews: route step 7

## Who reviews what

- Run `harness review <T> status`. It prints the round and, for each required reviewer still behind, the range that reviewer has to read. Dispatch those, each with ROOT, that range, and an output path `task/<T>/reports/review-<n>-<kind>.json`.
- Quick lane: `harness:fresh-eyes-reviewer`. Full lane: `harness:code-reviewer` and `harness:fresh-eyes-reviewer`. The first review of each starts at the base and reads the whole diff. Each later one starts at the commit that reviewer last covered and reads only the new commits.
- When `review status` lists `security`, also dispatch `harness:security-reviewer` with the triggers that line names, as well as ROOT, the range and the output path. It is required in either lane when the intent names a Risk area or the diff touches a Sensitive path. Its first review starts at the base and reads the whole diff, including commits from before the trigger. Later ones read the new commits. Status names the trigger. `done` fails when that review does not cover HEAD.
- The findings file names that start commit as `from`. Give each reviewer the earlier findings and what happened to them, and tell them not to repeat one. `fresh-eyes-reviewer` gets only file, line and summary, so it still sees no plan or contract.

## Recording and resolving

- Record each review with `harness review <T> record --file <json>`. A first review that does not start at the base, or a later one that names no `from` or leaves a gap, is refused. Fix P1/P2 findings, then `review resolve <id> --how fixed` or `--how rejected --reason wrong|intentional|not-worth-it --note "<why>"`. A rejection without one of those reasons is refused. Then run `review status` again and send the reviewers who are behind.

## The round cap

- When round 3 or later ends with a P1 or P2 still open, `review record` exits 3, sets an owner wait, and writes one Needs-you entry. The entry lists the open findings and the files flagged in more than one round. A clean round does not, and neither does a P3. A pre-existing finding does not block, and it needs no resolving. Name each pre-existing P1 or P2 under Needs you as a `[risk]` item, and each pre-existing P3 in the PR `## Notes`. The count is the most commits any one required reviewer has covered, so committing between reviewers does not lower it, plus one for each claim the Verifier sent back, except for a stale base. Rejecting findings or clearing the wait does not lift the cap. The owner allows exactly one more round with `harness owner-token <T> another-round "<their words>"`, or a tap in Roci or Tower; after the token, run `harness owner <T> another-round`; the cap lifts when that round ends with no P1 or P2 open. An owner `fix` resets the count. `done` refuses while the cap, or any other wait on the owner, is open. An unattended run parks on that wait; Autopilot shows it as blocked, with the reason.

## Without the plugin

**Running reviewers without the plugin.** Outside a plugin session the agents `harness:plan-reviewer`, `harness:code-reviewer`, `harness:fresh-eyes-reviewer` and `harness:security-reviewer` don't exist. Run each from its file, `<the build skill's base directory>/../../agents/<name>.md`:
- **Prompt:** the file's text below the frontmatter, then the values its `**Inputs**` line names, with absolute paths. `fresh-eyes-reviewer` gets no run folder. For the others, also give the path of [run-files.md](run-files.md), which holds their findings schema.
- **Model:** the `model` and `effort` in its frontmatter.
- **Cold start:** a new subagent or session for each reviewer, never a fork of this conversation and never your own context. If you can't start one, record nothing and `harness wait <T> owner "<why>"`.

Record each output file as usual.
