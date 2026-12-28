# 16: Reviewer scores are committed

**What to build:** The check that guards reviewers has something to compare. Each scored reviewer has a committed Reviewer score, and `eval check` fails when one is missing. Story 46.

**Blocked by:** None (can start immediately)

**Status:** ready-for-human (the baseline scoring; the code is done)

**Decided by the owner, 2026-12-27:**

- The PR waits, as a draft, until the owner commits `evals/scores.json` to its branch.
- CI lets a missing score through only while `evals/scores.json` does not exist. That commit turns the check on. The command itself fails from the start.
- A scoring run with no terminal and no `--yes` refuses, and starts no reviewer.
- `eval` starts its reviewers with the Verifier's permission flags, fixed in this ticket. Keeping the finished cases of a run that fails is left out.

**Decided by the owner, 2026-12-28:**

- The scoring is postponed. The PR into `main` does not wait for it, and this ticket stays open until `evals/scores.json` is committed.

- [x] `eval check` exits 1 when a scored reviewer has no saved score, and names the reviewer and the command
- [x] A scoring run asks before it spends tokens, and `--yes` skips the question
- [ ] Baseline scores for the code, fresh-eyes and security reviewers are committed (owner runs the scoring; ready-for-human for that step)
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
