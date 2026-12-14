# 07: Pre-existing findings

**What to build:** An old bug beside the change no longer blocks the run, and no longer has to be rejected as "not a bug". A reviewer marks it `pre-existing`, the handoff carries it to the owner, and the PR ships. A script guards the tag, so it cannot be used to dodge a finding. A finding can also list every other place the same bug appears, so that one fix round covers them all. See review roadmap Q5, and spec stories 38–44.

**Blocked by:** 04 (full eval set and baseline, because this changes both reviewer prompts)

**Status:** ready-for-agent

- [ ] A finding's origin is `new` or `pre-existing`; a missing origin means `new`, and any other value is refused
- [ ] `review record` refuses `pre-existing` when the run added or changed the cited line, measured from the merge base, and when that line does not exist at HEAD
- [ ] Reviewer prompts say that old code this change newly breaks, such as a caller nobody updated, is `new`
- [ ] A Pre-existing finding blocks neither `done` nor the round cap at any severity, and needs no resolving
- [ ] `done` fails when the handoff does not name every pre-existing P1/P2 under `## Needs you` as a `[risk]` item; a pre-existing P3 goes to the PR's `## Notes` with the other open P3s
- [ ] A finding may list other instances; `review` status shows them, and resolving the finding as fixed covers them all
- [ ] Reviewer prompts ask for every instance of a bug in one finding, not one finding per line
- [ ] The scorecard counts pre-existing findings per reviewer
- [ ] The run-file reference documents both fields
- [ ] The eval set gains one case with an old bug outside the diff, caught only when it is marked `pre-existing`
- [ ] Both reviewers are scored again and the new scores are committed; ask the owner before running them
- [ ] "Pre-existing finding" is added to CONTEXT.md
- [ ] Selftests cover the refused tag, a pre-existing P1 that passes `done` only when the handoff names it, and instances; `python3 selftest.py` passes; plugin version bumped
