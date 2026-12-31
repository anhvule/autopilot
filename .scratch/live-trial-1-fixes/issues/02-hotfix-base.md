# 02: The Verifier measures a Hotfix from its release branch

**What to build:** Spec decision 3; row 26. The Verifier takes its base from `[repo] base` of the trusted config and never asks whether the claim is a Hotfix. In the trial its reviews and its test count started where the Hotfix's history leaves `main`, so they covered the whole release, and a finding on a line the Hotfix did not touch blocked it.

- For a pull request that targets a branch other than `[repo] base`, the Verifier measures from that target: the fork for the reviews, the known-red comparison, the base test count and the adapter gates. What the pull request says decides, not the run's state, as `stale_base.of_pr` and `docs_problems` already do.
- The target is legitimate only when its name matches `[release] branch_template` of the trusted config (the committed one, or the approved copy). With no template, or a name that does not match, the claim is refused with words that name the key. A run cannot shrink its review by choosing a target.
- A finding whose cause the Hotfix did not add or change is a Pre-existing finding, as the glossary says: listed for the owner, never blocking. With the right fork this should follow; test it with a finding on an unchanged line of the release.
- `done` and the Verifier compare against the same commit for a Hotfix.
- The record keeps the base and fork it used. A Verification written before this change still reads.

**Where it is today:** `skills/build/scripts/verifier.py` `base_config`, `committed_config`, `tip`, `check_head` (fork), `finish_head`, `pr_problems`, the record at the end of `check_claim`; `skills/build/scripts/verifier_reviews.py` `review_head`, `start_of`, `triggers`, `old_line_problem`; `skills/build/scripts/recheck.py` `base_checks`, `count`; `skills/build/scripts/ci.py`, `skills/build/scripts/ci_pass.py`; `skills/build/scripts/hotfix.py` `target` already reads `[release] branch_template`.

**Blocked by:** None

**Status:** ready-for-human (built; the last box needs the overseer and trial 2)

- [x] A Hotfix claim is reviewed and counted from its release branch, tested with a release branch that is ahead of the base
- [x] A target that matches no template is refused and the refusal names `[release] branch_template`
- [x] A finding on a line the Hotfix did not change does not block and is shown as pre-existing
- [x] An ordinary claim against the base behaves exactly as before
- [x] Old Verification records load
- [x] `python3 selftest.py` is green
- [x] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

## Decided

- **One fork, worked out once.** `check_claim` finds the branch the PR targets and the commit where the head left it, and hands that commit to the checks, the reviews, the adapter gates and the docs pass. `harness ci` does the same.
- **What is trusted does not move.** The config, the contract with its declared removals, and the learned review checks still come from the base or the approved copy. Only what the change is compared with is the release branch.
- **A name fits when the template can give it for some deployed ref**: digits for `{major}` and `{minor}`, a dotted number for `{version}`, any text for `{ref}`. The deployed ref itself is not asked, because only the run's state has it. A template that is `{ref}` and nothing else fits no name, since it would fit every one. A template without a slot is one exact branch.
- **A refusal is the owner's.** It works as "the PR targets X, not main" does: the claim stays `claimed-done`, nothing runs, and no Review round is counted. The run cannot change the trusted config.
- **The reviewer still says what is pre-existing.** The Verifier only checks that the line is unchanged since the fork. A finding the reviewer calls new on an old line blocks, because old code that a change newly breaks is not pre-existing.
- **The record:** `base` and `base_sha` are the branch it was measured from and its newest commit, and `fork` is new. For an ordinary claim the first two hold what they held. A refused claim has the config's base and an empty `fork`.
- **`harness verify` prints** `MEASURED from <branch> at <commit>` for a Hotfix.
- **ADR 0007 has a dated paragraph**, because an earlier choice there (the gate-integrity handoff: "because a run could push that branch") is reversed by spec decision 3.

## Shown by

- `tests/test_hotfix_base.py`, committed first and seen to fail. One test of `tests/test_stale_base.py` got a template in its config and one more assertion: without the template its claim is refused now.
- The full suite: 2065 tests, OK, on macOS with 4 jobs. No test had to be run again by itself. Version 0.7.103.
- Open: the last box. The overseer opens the pull request after a review, and trial 2 shows it live.

## Known limits

- **Only the name is checked, as spec decision 3 says.** A run that can push could make `release/9.9` at a commit of its own and measure from it. Pushing to the base gave the same before. The guard denies a push to the release branch the run's state names, and not to every name the template can give.
- **An owner who names a branch with `--release-branch` that the template cannot give** is refused only at the Verifier. `investigate.md` tells the run to say so when it asks. Ticket 05 works on that question.
- **A CI pass on a Hotfix still does not count**, as before: the Verifier does the work itself. What CI checks is now measured from the release branch.
- **An open finding from a Verification made before this change** stays open until its reviewer calls it fixed or the owner dismisses it, also when it is on a line of the release.
- **`done` compares with the deployed commit**, which is where the head left the release branch. The two differ if somebody merges the release branch into the Hotfix by hand. `harness sync` refuses to do that.
