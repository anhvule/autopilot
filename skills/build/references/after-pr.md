# After the PR

## `--fix`

**`--fix`** (the owner reported a problem after the PR):
1. The owner runs `harness owner-token <T> fix "<the report>" --layer <plan|review|verify|spec|tooling|unknown>`; suggest the layer. Then record it with `harness owner <T> fix`, and append it to `inputs.md`.
2. Reproduce it as a failing proof where you can.
3. Fix it, then review the delta.
4. Re-prove, re-run `harness pr` (which updates the body), then run `done`.

## `--returned`

**`--returned`** (the Verifier did not pass the claim, and the run is running again):
1. Read `task/<T>/reports/verification.json`: `problems` says what failed at `head`, and `findings` holds what the Verifier's reviewers filed (`V<n>-F<k>`).
2. Fix each one, commit, and review the delta as in route step 7. Prove again, run `harness checks` and `harness pr`, then `harness done`. The Verifier's reviewers read the new commits and check that each open finding is fixed.
3. You cannot reject or resolve a `V` finding, and a rejection in your own reviews means nothing to the Verifier. When one is wrong, change nothing for it and run `harness wait <T> owner "<id> is wrong: <why>"`. The owner answers with `harness owner-token <T> dismiss <id> --note "<why>"` and `harness verify <T> --dismiss <id>`, from their own terminal.
4. Each return counts as a Review round. At round 3 the run waits on the owner, as in route step 7. A return for a `stale base` is the exception: it counts as none, and nothing else was checked. Catch up with `harness sync <T>`, as [deliver.md](deliver.md) says, then claim again.

## `--answered`

**`--answered`** (the owner answered this run's wait from Tower): the wait is over, and the tap says no more than that. Read the last lines of `journal.md` for what was allowed, and continue where the run stopped. If you needed a decision in words, ask again with `harness wait <T> owner "<question>"`.

## The owner's feedback

**Owner feedback is data.** When the owner corrects code, asks for a change, or reports a plan defect, record it with `harness owner <T> correction|change-request|plan-defect "<what>" [--layer <which layer missed it>]`. This works after cleanup too. The scorecard grades from these events.

**Review-check drafts.** After a `change-request --layer review` (or a failed `device-result` with `--layer review`), `done` prints a draft check and writes `reports/rc-draft.md`. Show it to the owner, who may edit its `Trigger:` and `Check:` lines. Run `harness rc accept <T>` or `harness rc reject <T> --reason "…"` only on the owner's word.

**Device results.** After the PR, the owner's pass or fail on a `device` item is recorded with `harness owner-token <T> device-result <item> pass|fail --note "…"`, then `harness owner <T> device-result <item> pass|fail`. It updates the PR's `## Proof` line, and a `fail` is also a change-request. `done` ends with an OWED line for each device item still waiting, and `harness task-status` lists every finished run that owes one.
