# 16: Reviewer scores are committed

**What to build:** The check that guards reviewers has something to compare. Each scored reviewer has a committed Reviewer score, and `eval check` fails when one is missing. Story 46.

**Blocked by:** None (can start immediately)

**Status:** done (closed by the owner without the baseline scores; they were added on 2026-12-29)

**Decided by the owner, 2026-12-27:**

- The PR waits, as a draft, until the owner commits `evals/scores.json` to its branch.
- CI lets a missing score through only while `evals/scores.json` does not exist. That commit turns the check on. The command itself fails from the start.
- A scoring run with no terminal and no `--yes` refuses, and starts no reviewer.
- `eval` starts its reviewers with the Verifier's permission flags, fixed in this ticket. Keeping the finished cases of a run that fails is left out.

**Decided by the owner, 2026-12-28:**

- The scoring is postponed. The PR into `main` does not wait for it, and this ticket stays open until `evals/scores.json` is committed.

**Closed by the owner, later on 2026-12-28:** there is no machine to run the scoring on now, so the ticket closes with its scoring box open. The reviewers had still never been scored then. The three commands in the handoff work whenever the owner wants the scores.

**The scores came later, on 2026-12-29,** through [live-proving 02](../../live-proving/issues/02-reviewer-baseline-scores.md), which has the figures. `evals/scores.json` is committed, so CI now fails on a missing or out-of-date score, for as long as that file is there.

- [x] `eval check` exits 1 when a scored reviewer has no saved score, and names the reviewer and the command
- [x] A scoring run asks before it spends tokens, and `--yes` skips the question
- [x] Baseline scores for the code, fresh-eyes and security reviewers are committed (after the ticket closed, by live-proving 02)
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
