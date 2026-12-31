# The run is not trusted with its own gates

**Status:** accepted (owner, 2026-12-26: adversarial threat model, with the Verifier as the boundary and checks and reviewers run twice per run)

Every gate the Done checker reads is a file the run can write, and every owner verb is a command the run can type. The 2026-12-26 review found a run can reach `done` exit 0, or mark itself delivered, without the Proof or the Review round the gate promises: `state --set` takes any key, the guard allows edits under `task/` and `.harness/`, `review record` accepts any JSON, and `owner go` checks no caller. That is acceptable only if the run is assumed to be honest. The owner has decided it is not: a run is treated as an adversary of its own gates.

A run has a shell under the owner's user account. No guard rule and no key on disk can stop such a process from writing a file or reading a key. So the gates cannot be made safe from inside the run.

## Decision

- **The run's `done` is a claim.** A run still ends when the Done checker exits 0, but that no longer delivers anything.
- **A Verifier decides delivery.** The Verifier is a harness process that the run did not start: Autopilot, CI, or the owner's own terminal. It works from the PR head in a fresh worktree and trusts nothing in the run folder. It runs the checks again, replays each Proof it can replay, and dispatches the required reviewers itself. Its result is a Verification, kept where the run cannot write.
- **Only a Verification sets Run status to delivered.** Autopilot calls a ticket delivered from the Verification, never from the run's state file, and Tower from Autopilot's ledger.
- **Owner verbs need the owner.** `owner go`, `owner another-round`, `owner fix`, `wait clear` and a Waiver are accepted only with an Owner token, which comes from a Tower tap or from the Verifier's terminal, never from the run's session. (Since 2026-12-29 also from the owner's answer in Roci: ADR 0008.)
- **The cheap layer stays.** The guard still denies the obvious writes and the CLI still refuses script-owned keys. These catch a fallible run early and cost nothing. They are not the security boundary.

## Consequences

- A run costs more: checks and reviewers run twice, once by the run and once by the Verifier. The run's own review becomes a fast inner loop; the Verifier's is the one that counts.
- A hand-started run with no Autopilot needs the owner to run the Verifier, or CI to run the part that needs no model.
- A Proof the Verifier cannot replay (a device result, a tx proof on a test account, a live probe) is listed as "run-attested" in the PR, and Review depth is raised for it.
- The run folder stops being evidence for delivery. Scorecards and Retro read the Verification too (since 0.7.73): its numbers replace the run's own once it passes, and a result the run called passed and the Verifier found false is an Overstatement, an Escape of layer `run`. A Grade still counts only what the owner had to correct.

## CI (2026-12-27)

A CI pass stands in for the Verifier's checks and replay only when nothing the run controls chose what ran: the workflow file is the same on the PR and on the base, it names the harness by commit, and the check commands come from the base's config. The PR must have had no other base, because GitHub takes the workflow from the merge of the head and the PR's base at that moment. The Verifier compares the PR head, the commit where it left the base, the config and each Proof with its own. In every other case it does the work itself.

The PR's own code still runs in the CI job, under the same user as the harness, and could tamper with the result. That is the same exposure as on the owner's machine, where a Verification already runs the PR's code. `pull_request_target` would not change it, and would give that code a more trusted context, so it is not used.

## A Hotfix's base (2027-01-01)

The Verifier measured every PR from the base. A Hotfix leaves its release branch, so its reviews and its test count covered the whole release (live trial 1, row 26). It is measured from the branch its PR targets now: the reviews, the known-red comparison, the test count, the adapter gates and the docs pass. The config, the contract and the learned review checks still come from the base.

The run chooses that target, and with it what the reviews leave out. So the target counts only when `[release] branch_template` of the trusted config can give its name. Without the key, or with another name, the claim is refused, and that is the owner's to settle.

The name is all that is checked. A run that can push could make a branch whose name fits and measure from that, as one that can push to the base could already. The Verification keeps the branch and the commit, and `harness verify` prints them.

## A question is a gate like the others (2027-01-01)

A blocking question was the one gate a run could close by itself: `clarify answer --by owner` took whatever name was typed. In live trial 1 (row 10) a go opened the question of the release branch. It set no wait and showed nowhere, and the run closed it as the owner, on a sentence from another run three weeks earlier.

In a run Autopilot started, a blocking question is now an owner wait, whoever the run would name as the one who answers. Only an Owner token closes it, and the answer is what the token says: `harness owner-token <T> answer <Qn> "<words>"` from the owner's terminal, or their choice or words through `autopilot answer`. An earlier answer of theirs is no answer to this question. It is offered as the first choice, with where they said it, and they decide.

Whether Autopilot started the run is read from its Ledger, not from the run's own state. A run the owner started by hand or adopted has them in its session, so nothing changes there. As with the other verbs this stops a fallible run: the clarify file can still be edited by hand, and the Verifier stays the boundary.

## Considered options

- **Sign gate files with a key the model cannot read.** Rejected as the boundary: the run's shell runs as the owner, so it can read any key the harness scripts can, Keychain included. Kept only as tamper evidence inside the Verification store.
- **Deny more in the guard.** Rejected as the boundary: a shell can write a file in more ways than a pattern list can name.
- **Run the model as a separate OS user or in a sandbox.** Not rejected; it is the stronger form of the same idea and is a later milestone. The Verifier is needed either way, because a sandboxed run can still fake a review file.
