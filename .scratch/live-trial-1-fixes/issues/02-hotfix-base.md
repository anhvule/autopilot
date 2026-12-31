# 02: The Verifier measures a Hotfix from its release branch

**What to build:** Spec decision 3; row 26. The Verifier takes its base from `[repo] base` of the trusted config and never asks whether the claim is a Hotfix. In the trial its reviews and its test count started where the Hotfix's history leaves `main`, so they covered the whole release, and a finding on a line the Hotfix did not touch blocked it.

- For a pull request that targets a branch other than `[repo] base`, the Verifier measures from that target: the fork for the reviews, the known-red comparison, the base test count and the adapter gates. What the pull request says decides, not the run's state, as `stale_base.of_pr` and `docs_problems` already do.
- The target is legitimate only when its name matches `[release] branch_template` of the trusted config (the committed one, or the approved copy). With no template, or a name that does not match, the claim is refused with words that name the key. A run cannot shrink its review by choosing a target.
- A finding whose cause the Hotfix did not add or change is a Pre-existing finding, as the glossary says: listed for the owner, never blocking. With the right fork this should follow; test it with a finding on an unchanged line of the release.
- `done` and the Verifier compare against the same commit for a Hotfix.
- The record keeps the base and fork it used. A Verification written before this change still reads.

**Where it is today:** `skills/build/scripts/verifier.py` `base_config`, `committed_config`, `tip`, `check_head` (fork), `finish_head`, `pr_problems`, the record at the end of `check_claim`; `skills/build/scripts/verifier_reviews.py` `review_head`, `start_of`, `triggers`, `old_line_problem`; `skills/build/scripts/recheck.py` `base_checks`, `count`; `skills/build/scripts/ci.py`, `skills/build/scripts/ci_pass.py`; `skills/build/scripts/hotfix.py` `target` already reads `[release] branch_template`.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] A Hotfix claim is reviewed and counted from its release branch, tested with a release branch that is ahead of the base
- [ ] A target that matches no template is refused and the refusal names `[release] branch_template`
- [ ] A finding on a line the Hotfix did not change does not block and is shown as pre-existing
- [ ] An ordinary claim against the base behaves exactly as before
- [ ] Old Verification records load
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2
