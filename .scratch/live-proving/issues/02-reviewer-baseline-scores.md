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

**Status:** ready-for-agent

- [ ] `evals/scores.json` is committed with a score for each of the three reviewers
- [ ] `python3 skills/build/scripts/harness.py eval check` exits 0
- [ ] The PR lists every miss and every false alarm, per reviewer
- [ ] No reviewer prompt, eval case or `run-files.md` line changed
- [ ] review-quality 03, 04, 05, 07 and 09 and the gate-integrity handoff say the scores exist, with the figures
- [ ] `python3 selftest.py` passes
