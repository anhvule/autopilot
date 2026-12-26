# 22: Typed run state vocabulary and short skill

**What to build:** Run state is read through one typed object over the same file. Code and output use `CONTEXT.md`'s terms. The build skill is short, with detail in references. Stories 55, 58, 59.

**Blocked by:** 20

**Status:** ready-for-agent

- [ ] Booleans are booleans; each key is named once; the file format is unchanged
- [ ] `cmd_review` and `cmd_doctor` are split along record, resolve, status and per-check lines
- [ ] `lesson` becomes Review check, `build id` becomes Build fingerprint, and Tower stops using verdict for handoff text, in code, output and Scorecard keys, with old Scorecards still readable
- [ ] The build skill is under 2,000 words, the rest moved to references, and a selftest holds the budget
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
