# 05: Every required reviewer covers HEAD

**What to build:** `done` no longer passes when a required reviewer has only seen older code. Review is counted in Review rounds: one pass of every required reviewer over one commit. That is fresh in the quick lane, and code and fresh in the full lane. A reviewer's first review reads the whole diff, and each later one starts at the commit it last covered, so no commit goes unread. The harness tells the run who still has to read what. See review roadmap Q7, and spec stories 30–37 and 67.

**Blocked by:** 04 (full eval set and baseline, because this changes both reviewer prompts)

**Status:** ready-for-human (built and scored; one box needs the owner)

**Scored on 2026-12-29** through [live-proving 02](../../live-proving/issues/02-reviewer-baseline-scores.md), with this ticket's prompts: `code-reviewer` 10 of 11 bugs caught and 1 false alarm on the 3 clean cases, `fresh-eyes-reviewer` 10 of 11 and none.

**Missing (checked 2026-12-28):** the box about a missing starting commit no longer holds as written: gate-integrity 04 made it true only for a reviewer's first review. A later review with no `from` is refused, and one in an older run folder covers nothing. The owner decides whether to reword that box.

- [x] A findings file says which commit its review started from
- [x] `review record` refuses a first review that does not start at the base, and a later one that does not start at that reviewer's last covered commit
- [ ] A findings file with no starting commit counts as a whole-diff review, so older run folders still work
- [x] `review` status prints the round number, the reviewers this round needs, and the range each still has to read
- [x] `done` fails unless every required reviewer covers HEAD, naming each one that is behind and its range
- [x] After a base merge, a later review covers only what the merge and the run changed since that reviewer's last review
- [x] Reviewers are given the earlier findings with their outcomes and told not to repeat one; `fresh-eyes-reviewer` gets only file, line and summary, so it still sees no plan
- [x] The scorecard's `review_rounds` counts rounds, so one full-lane round is 1
- [x] The build skill's review step dispatches what `review` status lists, and the run-file reference documents the new field
- [x] Both reviewers are scored again and the new scores are committed; ask the owner before running them
- [x] "Review round" is added to CONTEXT.md
- [x] Selftests cover each reviewer left behind, a range with a gap, a missing starting commit, and the round count in both lanes; `python3 selftest.py` passes; plugin version bumped
