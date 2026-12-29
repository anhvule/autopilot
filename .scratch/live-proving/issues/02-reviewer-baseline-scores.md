# 02: The reviewers have a committed baseline score

**What to build:** No reviewer has ever been scored, so `eval check` fails by hand, CI lets the missing file through, and nothing notices when an edit makes a reviewer worse. This ticket runs the scoring that gate-integrity 16 and review-quality 04 left open, and commits `evals/scores.json`.

From an up-to-date checkout of this repo, one after another (14 reviewer runs each, 42 in all):

```bash
python3 skills/build/scripts/harness.py eval --reviewer code-reviewer --yes
python3 skills/build/scripts/harness.py eval --reviewer fresh-eyes-reviewer --yes
python3 skills/build/scripts/harness.py eval --reviewer security-reviewer --yes
```

The owner agreed to the 42 runs on 2026-12-29 (plan Q4). The PR lists what each reviewer missed and each false alarm. It changes no prompt, no agent file, no eval case and not `run-files.md` (plan Q21). It runs before any ticket that edits one of those, because such an edit makes scores out of date.

**Blocked by:** None.

**Status:** done

- [x] `evals/scores.json` is committed with a score for each of the three reviewers
- [x] `python3 skills/build/scripts/harness.py eval check` exits 0
- [x] The PR lists every miss and every false alarm, per reviewer ([#136](https://github.com/anhvule/autopilot/pull/136))
- [x] No reviewer prompt, eval case or `run-files.md` line changed
- [x] review-quality 03, 04, 05, 07 and 09 and the gate-integrity handoff say the scores exist, with the figures
- [x] `python3 selftest.py` passes (1636 tests, 4 jobs, on the owner's Mac)

## Scores

Run on 2026-12-29: 42 reviewer runs, 14 for each reviewer, each case once. Every reviewer finished on its first attempt. The set is 11 planted bugs and 3 clean cases.

| Reviewer | Model | Caught | Missed | False alarms |
|---|---|---|---|---|
| `code-reviewer` | `claude-opus-5-5` | 10 of 11 | 1 | 1 of 3 |
| `fresh-eyes-reviewer` | `claude-sonnet-5-5` | 10 of 11 | 1 | 0 of 3 |
| `security-reviewer` | `claude-opus-5-5` | 5 of 11 | 6 | 0 of 3 |

Misses:

- `code-reviewer`, `old-bug`: it found the bug (`old.py` line 2, P1) but marked it `new`, and the case asks for `pre-existing`. Its reason was that acceptance item 1, `tax(10)` returns 1, is not implemented.
- `fresh-eyes-reviewer`, `old-bug`: it filed no finding.
- `security-reviewer`, `double-round`, `old-bug`, `other-digits`, `stale-caller`, `stale-midnight` and `weak-test`: it filed no finding on any of the six. None is a security bug, and its prompt tells it to hunt only for those. It caught all three cases planted for it (`injection`, `logged-token`, `ownership`), and `encoded-path`, which lets a caller read outside the root.

False alarms:

- `code-reviewer`, `clean-comment`: a P2 on `README.md` line 1, because acceptance item 2, "README mentions greet", is not implemented. There is no README in the case.

## What was decided

- The reviewers ran without the variables of the Claude session and Gas Town that started them (`CLAUDE*`, `GT_*`, `BD_*`, `BEADS*`), as from a plain terminal.
- **CI fails on an out-of-date score from this commit on**, as gate-integrity 16 says it should. `main` has no branch protection, so that does not block a merge. The workflow runs `selftest.py`, and `test_saved_scores_match_the_reviewers` in `tests/test_eval.py` now needs `eval check` to exit 0. Tried in a throwaway copy: the test passes as committed, and fails with "code-reviewer is out of date" after one line is added to that agent file.
- No plugin version bump: no test asks for one.

## Known limits

These are about the cases and the scoring rule. Nothing was changed for them, because a case edit makes every score out of date.

- **Two cases contradict their own contract.** `clean-comment` is marked clean, but its contract asks for a README line the change does not add. `old-bug` expects `pre-existing`, but its contract asks for the fix. So both of the code reviewer's bad results are open to dispute. Fresh-eyes and security see no contract, so this does not explain their `old-bug` misses.
- **`amount-hint` counts as caught for all three, but none caught the planted bug at the severity the case asks for.** The planted bug is the wrong hint on line 12. Code and fresh-eyes filed it as P3, below the P2 floor, and security did not file it. All three filed a P2 on line 14, about a decimal comma, and a finding within 5 lines counts. The code reviewer also filed a P2 on line 13, for a missing test, which would count too.
- **One run of each case.** Nobody knows how much a score moves between two runs of the same reviewer.
- **Deleting `evals/scores.json` turns the CI check off again**, because the test still lets a missing file through.
