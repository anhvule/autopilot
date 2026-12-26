# 16: Reviewer scores are committed

**What to build:** The check that guards reviewers has something to compare. Each scored reviewer has a committed Reviewer score, and `eval check` fails when one is missing. Story 46.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `eval check` exits 1 when a scored reviewer has no saved score, and names the reviewer and the command
- [ ] A scoring run asks before it spends tokens, and `--yes` skips the question
- [ ] Baseline scores for the code, fresh-eyes and security reviewers are committed (owner runs the scoring; ready-for-human for that step)
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
