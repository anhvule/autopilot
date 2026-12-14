# 10: Undo and Size lines

**What to build:** The PR tells the owner how to undo the change and how big it is. `## Risk` gains `Undo:`, written by the run, and `Size:`, computed by the script. A change that can't be undone, or one over 1,000 changed lines, makes Review depth `read the diff`. Both lines can only raise the depth. Neither the size nor a one-way change blocks delivery; only a missing or wrong line does. See review roadmap Q8, and spec stories 70–78.

**Blocked by:** 02 (Sensitive paths, which changes the same depth computation)

**Status:** ready-for-agent

- [ ] The run gives the undo text to `harness risk`, which stores it and prints the `Undo:` line with the rest of the section
- [ ] The text is `revert the PR`, the steps needed when a revert is not enough, or `one-way — <why>`; an empty text, or `one-way` with no reason, is refused
- [ ] `one-way` computes `read the diff`
- [ ] `Size:` shows added lines, removed lines and file count from the merge base, as in `Size: +420 −80, 9 files`
- [ ] More than 1,000 changed lines computes `read the diff`; lock files and files marked `linguist-generated` do not count toward the limit, but do count in the line
- [ ] Over the limit, the handoff must say under `## Decided for you` that the PR is over 1,000 lines and why the ticket was not split; `done` fails without it
- [ ] `pr` and `done` refuse a body where either line is missing or differs from the computed one
- [ ] The build skill says a migration, a changed config or data already written usually needs more than `revert the PR`
- [ ] The scorecard records the size and whether the change is one-way
- [ ] The Forward-port body follows the same rule
- [ ] `run-files.md` documents both lines, and "Review depth" is updated in CONTEXT.md
- [ ] The shared test fixture supplies a default undo text, so tests about something else stay unchanged
- [ ] Selftests cover a plain revert, steps, one-way, an empty reason, a diff over the limit, and a large lock file that stays under it; `python3 selftest.py` passes; plugin version bumped
