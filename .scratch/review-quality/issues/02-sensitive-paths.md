# 02: Sensitive paths raise Review depth

**What to build:** A run can no longer tell the owner to skim a change to a risky file. A Sensitive path is a changed file that matches a short built-in list of globs, or globs the repo adds in config. When the diff touches one, `## Risk` names it, and Review depth is at least `read the risky files`, whatever the run declared. The Lane does not change. The existing word patterns in `risk.py` stay as they are: they only pick files for a declared area, and are too loose to be a trigger. See review roadmap Q2, and spec stories 48–58.

**Blocked by:** None (can start immediately; after 01 in the agreed order)

**Status:** ready-for-agent

- [ ] The built-in list is the one in the roadmap's "Defaults" section, matched without regard to case
- [ ] `[review] sensitive` in the config adds globs; it cannot remove a built-in one
- [ ] A quick run with `Risk areas: none` that changes a Sensitive path computes `read the risky files` and lists that file
- [ ] With a declared area as well, the list is both sets of files, without duplicates
- [ ] `## Risk` carries one `Sensitive path: <path>` line per match, in either lane; `pr` and `done` refuse a body that lacks one
- [ ] A full or investigate run still computes `read the diff`
- [ ] Touching a Sensitive path never changes the Lane
- [ ] Matches come from the run's changed files, measured from the merge base; a deleted or renamed file counts under its old path too
- [ ] `DesignSystem/Colors.swift`, `src/assign.ts`, `src/author.ts` and `HomeViewModel.swift` match nothing built in
- [ ] The scorecard records the Sensitive paths and the computed depth, and stays correct after the worktree is cleaned up
- [ ] The config template documents the setting, harness-init offers it, and `doctor` warns about a glob that matches no file
- [ ] `run-files.md` and the build skill describe the new lines
- [ ] "Sensitive path" is added to CONTEXT.md, and "Review depth" is updated
- [ ] Selftests drive an undeclared touch, a config glob, a declared area plus a match, and the paths that must not match, through `pr` and `done`; `python3 selftest.py` passes; plugin version bumped
