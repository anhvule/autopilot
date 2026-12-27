# 22: Typed run state vocabulary and short skill

**What to build:** Run state is read through one typed object over the same file. Code and output use `CONTEXT.md`'s terms. The build skill is short, with detail in references. Stories 55, 58, 59.

**Blocked by:** 20

**Status:** ready-for-agent

**Decided by the owner, 2026-12-27:**

- Three PRs: the renames and command splits, then the typed run state, then the short skill.
- Line 104 of `run-files.md` changes. The reviewers are scored after the first PR is merged.
- New Scorecards carry only the new key. Old ones are read.
- Only what every run needs stays in the skill. The rest moves to references, each with a pointer that says when to read it.

- [x] Booleans are booleans; each key is named once; the file format is unchanged
- [x] `cmd_review` and `cmd_doctor` are split along record, resolve, status and per-check lines
- [x] `lesson` becomes Review check, `build id` becomes Build fingerprint, and Tower stops using verdict for handoff text, in code, output and Scorecard keys, with old Scorecards still readable
- [ ] The build skill is under 2,000 words, the rest moved to references, and a selftest holds the budget
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
