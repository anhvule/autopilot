# After the PR

## `--fix`

**`--fix`** (the owner reported a problem after the PR):
1. The owner runs `harness owner-token <T> fix "<the report>" --layer <plan|review|verify|spec|tooling|unknown>`; suggest the layer. Then record it with `harness owner <T> fix`, and append it to `inputs.md`.
2. When that prints `FIX <n> pinned at <sha>`, the fix needs a Reproduction: a check that fails on `<sha>`, the PR head the owner saw, and passes on your tree. Write that check first, before you fix anything.
3. Fix it, commit, and review the delta.
4. Prove the Reproduction: `harness prove <T> A<k> --method <unit|e2e|api> --reproduction --cmd "<the check>"`. `A<k>` is the item the bug is about, and its own Proof stays as it is. The harness runs the command on `<sha>` with your new test files copied in, then on your tree.
   - **It passed on `<sha>`, or could not run there:** it is recorded `not-verified`, with the reason. A check that imports something only the fix adds cannot run there: test through what was there before.
   - **No command can show the bug:** `--reproduction --result not-verified --note "<why>"`. Try first. A bug that needs a running server needs a command that starts it under `{root}`; `{port}` is refused, because it reaches the fixed code.
   - **Say each `not-verified` one** on one line, in the PR's `## Proof` and in the handoff: `The Reproduction of fix <n> is not-verified: <why>`. When `prove` or the Verifier calls it Run-attested, say that in `## Proof`: `The Reproduction of fix <n> is Run-attested: <why>`.
   - **Several fixes** each have their own pin and need their own check: add `--owner-fix <n>`. Without it, the oldest fix with none is meant.
   - **A later commit or `harness sync`** makes it stale: prove it again. The pinned commit never moves.
5. Prove the items again, re-run `harness pr` (which updates the body), then run `done`. The Verifier runs each Reproduction on both commits itself, and a fix stays open until it passes.

A `fix` that prints no `FIX` line needs none of this: the run has no PR yet, is an Incident (its Reproduction is the one in [investigate.md](investigate.md)), or recorded the fix with an older version.

## `--ci`

**`--ci`** (CI is red on the PR, or the PR conflicts with its base):
1. Read what is wrong, and change nothing yet: `gh pr checks <pr>`, then `gh run view <id> --log-failed` for each failed GitHub Actions run. A conflict has no log.
2. Run `harness ci-fix <T>`. It asks GitHub itself, records the failing checks or the conflict, and makes the run active again. It needs no Owner token and lowers no Grade. When it refuses, there is nothing for you to fix: report what it says and stop. It also refuses while the Verifier works on your claim. Never record what the owner reported this way: that is `--fix`.
3. **Red:** reproduce the failure here with the command the log shows, then fix the cause. If it cannot fail here, say so in the PR's `## Notes`. **Conflict:** run `harness sync <T>`, with the conflict rules in [deliver.md](deliver.md).
4. Commit, review the delta, run `checks`, prove the items again, then `pr` and `done`, as for any change. The Verifier checks the new head.

**A fix that would change what the PR does is never yours to make.** Stop before you change anything and ask: `harness clarify <T> ask --blocking --context "<what CI says>" --options "<the choices>"`. Two changes always count as one, however small: an edit to a CI workflow file, and an edit to a test so that it passes. Do not make the change first and ask afterwards.

**An outage** is a failure from outside the code: a registry that did not answer, a runner that was lost. Only then, in place of step 2, run `harness ci-fix <T> --rerun --log-line "<a whole line of the failed log>"`. Give the line without the job, the step and the time that `gh` puts before it. A part of a line, or one under 15 characters, is refused. The line has to show the outage: the owner reads it in the handoff and judges it. Repeat `--log-line` when several runs failed for different reasons.
- It restarts the failed runs and leaves the run as it was, so there is nothing more to do: stop there.
- It works once for each commit. The second time, or when a failed check is not GitHub Actions, it records a wait on the owner and exits 3. Never restart CI yourself with `gh run rerun`.
- A test that fails now and then is not an outage. Neither is a failure you cannot explain.

## `--returned`

**`--returned`** (the Verifier did not pass the claim, and the run is running again):
1. Read `task/<T>/reports/verification.json`: `problems` says what failed at `head`, and `findings` holds what the Verifier's reviewers filed (`V<n>-F<k>`).
2. Fix each one, commit, and review the delta as in route step 7. Prove again, run `harness checks` and `harness pr`, then `harness done`. The Verifier's reviewers read the new commits and check that each open finding is fixed.
3. You cannot reject or resolve a `V` finding, and a rejection in your own reviews means nothing to the Verifier. When one is wrong, change nothing for it and run `harness wait <T> owner "<id> is wrong: <why>"`. The owner answers with `harness owner-token <T> dismiss <id> --note "<why>"` and `harness verify <T> --dismiss <id>`, from their own terminal. When only the owner can settle another problem, ask with `harness wait <T> owner "Verifier: <what they must do>"`. Start the reason exactly so: a Verification that passes ends a wait that starts with a finding's id or with `Verifier`, and a dismissal ends the one about its finding. Never start any other question that way, or it ends unanswered.
4. Each return counts as a Review round. At round 3 the run waits on the owner, as in route step 7. A return for a `stale base` is the exception: it counts as none, and nothing else was checked. Catch up with `harness sync <T>`, as [deliver.md](deliver.md) says, then claim again.

## `--answered`

**`--answered`** (the owner answered this run's wait from Roci or Tower): the wait is over, and the tap says no more than that. With `--investigate` beside it, the owner may have answered the Diagnosis gate: see [investigate.md](investigate.md). Read the last lines of `journal.md` for what was allowed, and continue where the run stopped. When it was a blocking question, `harness clarify <T> status` has the owner's answer. When it was the choice about a Forward-port, run `harness forward-port <T>`: it says what they chose, or goes on. If you needed a decision in words, ask with `harness clarify <T> ask --blocking`: see [owner.md](owner.md).

## The owner's feedback

**Owner feedback is data.** When the owner corrects code, asks for a change, or reports a plan defect, record it with `harness owner <T> correction|change-request|plan-defect "<what>" [--layer <which layer missed it>]`. This works after cleanup too. The scorecard grades from these events.

**Review-check drafts.** After a `change-request --layer review` (or a failed `device-result` with `--layer review`), `done` prints a draft check and writes `reports/rc-draft.md`. Show it to the owner, who may edit its `Trigger:` and `Check:` lines. Run `harness rc accept <T>` or `harness rc reject <T> --reason "…"` only on the owner's word.

**Device results.** After the PR, the owner's pass or fail on a `device` item is recorded with `harness owner-token <T> device-result <item> pass|fail --note "…"`, then `harness owner <T> device-result <item> pass|fail`. It updates the PR's `## Proof` line, and a `fail` is also a change-request. `done` ends with an OWED line for each device item still waiting, and `harness task-status` lists every finished run that owes one.
