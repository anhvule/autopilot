# 17: Escapes draft a review check

**What to build:** Gap T2 (plan Q15). Spendly's `review-checks.md` is empty, and the amount-hint escape is exactly what a review check is for. When an owner `change-request --layer review` has been recorded on a run, `done` prints a draft review check (trigger and check, written from the change-request note) and writes it to `reports/rc-draft.md`. `harness rc accept <T>` appends it to `.harness/review-checks.md` with the next RC number. `harness rc reject <T> --reason …` journals the reason. A draft is never added without the owner's command.

**Blocked by:** 13 (a device `fail` also records a change-request, and this ticket must handle it).

**Status:** ready-for-agent

- [ ] After a `change-request --layer review`, `done` writes `reports/rc-draft.md` and prints it
- [ ] `rc accept` appends it with the next RC number; `review-checks.md` is otherwise unchanged
- [ ] `rc reject` journals the reason and leaves `review-checks.md` alone
- [ ] Without a review-layer change-request, no draft is written
- [ ] `python3 selftest.py` passes
