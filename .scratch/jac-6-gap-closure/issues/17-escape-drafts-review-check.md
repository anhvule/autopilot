# 17: Escapes draft a review check

**What to build:** Gap T2 (plan Q15). Spendly's `review-checks.md` is empty, and the amount-hint escape is exactly what a review check is for. When an owner `change-request --layer review` has been recorded on a run, `done` prints a draft review check (trigger and check, written from the change-request note) and writes it to `reports/rc-draft.md`. `harness rc accept <T>` appends it to `.harness/review-checks.md` with the next RC number. `harness rc reject <T> --reason …` journals the reason. A draft is never added without the owner's command.

**Blocked by:** 13 (a device `fail` also records a change-request, and this ticket must handle it).

**Status:** done

`done` drafts the oldest review-layer change request that has no decision yet, so several requests are handled one at a time. The draft quotes the note in its `Trigger:` line; the owner may edit the `Trigger:` and `Check:` lines before `rc accept`. A failed `device-result` takes `--layer review` to draft too. `done` runs only on an active run, so a request recorded after `cleanup` gets no draft. The version is `0.7.16`.

- [x] After a `change-request --layer review`, `done` writes `reports/rc-draft.md` and prints it
- [x] `rc accept` appends it with the next RC number; `review-checks.md` is otherwise unchanged
- [x] `rc reject` journals the reason and leaves `review-checks.md` alone
- [x] Without a review-layer change-request, no draft is written
- [ ] `python3 selftest.py` passes — macOS, Python 3.12: 704 ran, 702 passed after the version bump. The 2 failures also happen on `origin/main` (`OtpTyping` killed-command exit status; `DoctorPluginFreshness` `/var` vs `/private/var`).
