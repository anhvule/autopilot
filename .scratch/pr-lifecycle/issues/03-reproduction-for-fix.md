# 03: Reproduction for `--fix`

**What to build:** When the owner reports a problem after the PR and the run goes into `--fix`, the fix must start from a check that failed before it. Recording an owner `fix` pins the PR head at that moment (proposed state key `fix_from_sha`, one per fix event). `prove --reproduction`, today refused outside investigate runs, is accepted on a run with an open owner fix, with "before" being the pinned head instead of the deployed ref; new test files are carried onto that tree as the Incident path already does. Fails before and passes after is a pass; passing before is `not-verified` ("did not reproduce before the fix"); a reproduction that can't be run is `not-verified` with a note. A new done gate refuses an open owner fix with no reproduction proof, and the Handoff names each `not-verified` one on one line. Incident behavior is unchanged. See roadmap capability B and spec stories 13–23.

**Blocked by:** None (can start immediately)

**Status:** done

**Decided by the owner, 2026-12-28.** The ticket is older than the Verifier, Owner tokens, the typed run state and `harness sync`.

- The Verifier runs each Reproduction itself, on the PR head and on the pinned head. One that passes on the pinned head goes back to the run. One that cannot run there is Run-attested. This is stricter than an Incident, whose earlier failure is still the run's word.
- The pinned head is the PR head when the owner mints the `fix` token: the code they saw. No token is minted when it cannot be read.
- `not-verified` with a note is enough for a bug no check can show, and needs no Owner token. The handoff and the PR's `## Proof` both have to say so.

**Where this differs from the text above:**

- The pin is not in the run state (`fix_from_sha`). It is signed, in the Verification store (`_fixes/<T>.json`), because a run can edit its state file.
- A fix is open until a Verification passes, not until `done`: `done` is a claim, and the Verifier can send it back.
- The Reproductions are in `verify/owner-fix.jsonl`, apart from the run's Proofs. So one that is `not-verified` takes no item's pass away, two fixes on one item are both kept, and the item still needs its own Proof. The method is the check's, not the item's.
- The rule is in `after-pr.md`, where `--fix` moved.

**Choices the ticket left open:**

- A fix with no PR (it can answer a round cap), one on an Incident run, and one recorded before this version pin nothing and need no Reproduction.
- A pin belongs to one PR, so a new run of the ticket does not inherit it.
- Two open fixes cannot rest on the same command. `prove` refuses it, and so does the Verifier.
- After a commit or a `harness sync` the Reproduction is proven again on the new tree. The pin stays.
- With an open fix `done` always ends as a claim, even on a head that was verified before the fix was reported.
- An `api` Reproduction is run by the Verifier in every repo, also where the adapter has no server: the command starts its own.
- A damaged row in `verify/owner-fix.jsonl` counts as none, and the fix is proven again.
- A pin file that was changed by hand stops the run instead of reading as "no fix".
- From #86 (`436d512`, `34c5db4`): the flow, the gate, the one-line rule, the shared-command rule and its tests. Not ported: the state keys and closing at `done`.

**Known limits:**

- A command with `{port}` is refused, as for an Incident. An API bug needs a check that starts what it tests under `{root}`, or ends `not-verified`.
- A check that fails on the pinned head for another reason than the bug still counts as red. Whether it shows the bug is for the reviewers.
- Only test files are copied to the pinned head. A check that needs another new file fails or cannot load there.
- Nothing stops a run that gives up on a Reproduction too early. The PR and the handoff say so.
- Deleting the pin file removes the pins, as with every file of that store (ADR 0007).
- A `fix` token cannot be minted when the PR's head commit is not here and its branch is deleted on the remote. Restore the branch first.
- A failing Reproduction does not count toward the Retry cap.
- CI has no pins, so the Verifier runs the Reproductions even when a CI pass counts. That takes a worktree of the PR head and one of each pinned head.

- [x] `owner <T> fix` records the current PR head for that fix; two fixes are pinned separately
- [x] `prove --reproduction` is accepted on a run with an open owner fix and refused, as today, on an ordinary run with none
- [x] A reproduction that fails on the pinned head and passes on the fixed tree is recorded as pass
- [x] A reproduction that already passes on the pinned head is recorded `not-verified`, never pass
- [x] `done` fails while an owner fix has neither a reproduction proof nor a `not-verified` with a note
- [x] The Handoff must name every `not-verified` reproduction on one line
- [x] Investigate-run Reproductions against the deployed ref and on the Forward-port behave exactly as before
- [x] The build skill's `--fix` step states the rule instead of "where you can"
- [x] Selftests cover pass, passes-before, no-proof and two-fix cases; `python3 selftest.py` passes; plugin version bumped
