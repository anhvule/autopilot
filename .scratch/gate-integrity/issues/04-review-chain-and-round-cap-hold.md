# 04: Review chain and round cap hold

**What to build:** A Review round cannot be skipped, miscounted or closed without the owner. A later review must start where that reviewer last stopped. The round count follows commits covered. Past the cap, only the owner's answer allows more, and `done` refuses while an owner wait is open. Stories 8–12.

**Blocked by:** 02

**Status:** ready-for-agent

- [ ] A review record after a reviewer's first is refused without a starting commit, or with one that is not the commit that reviewer last covered
- [ ] Committing between two reviewers no longer holds the round count at 1
- [ ] After the cap, `review resolve --how rejected` does not clear the cap and `done` exits 1
- [ ] `done` has a gate `no owner wait open` that fails while any owner wait or round cap is recorded; delivery does not wipe an open wait
- [ ] After a Retry cap, `checks` and `prove` for that Failure class are refused until the owner answers
- [ ] The cap and `done` still share one rule for which findings block
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
