# Spec: gate integrity, speed and structure

**Status:** ready-for-agent

Source: the two-axis code review of 2026-12-26 at `6ad8e80` (PR #93). Vocabulary: `CONTEXT.md`, plus "New terms" below. Architecture: ADR 0001 (shared core + stack adapter), ADR 0002 (goal-first), ADR 0004 (hooks fail closed), ADR 0007 (the run is not trusted with its own gates).

Ordered delivery, in four milestones and 26 tickets. One ticket and one draft PR at a time. Milestone M1 has no blockers and goes first.

- **M1 Honest checkers** (01–07): each gate does what `CONTEXT.md` says, even for an honest run.
- **M2 Verifier** (08–13, 23, 24, 26): delivery is decided outside the run.
- **M3 Operating** (14–16): Tower, Autopilot and the Reviewer score.
- **M4 Speed and structure** (17–22, 25): the guard's latency, the selftest's time, and the core/adapter seam.

## New terms (to add to `CONTEXT.md` when their ticket lands)

- **Verifier**: the harness process, not started by the run, that decides whether a run is delivered. _Avoid_: auditor, second run.
- **Verification**: the Verifier's record for one PR head: checks, replayed Proofs, reviews, and pass or fail. _Avoid_: verdict (that is a Diagnosis's conclusion), attestation.
- **Run-attested**: a Proof the Verifier could not replay, so only the run vouches for it.
- **Owner token**: what an owner verb must carry to be accepted; it comes from a Tower tap or the Verifier's terminal.
- **Script-owned key**: a run-state key that only a harness command may change (status, lane, review and round keys, waiting keys).

## Problem Statement

The owner reads a draft PR because the harness says it is proven and reviewed. Today the run that wrote the code can also write that statement:

- **A run can mark itself delivered.** `state --set` accepts any key, so one command sets the status Autopilot announces, or lowers the Lane.
- **A run can write its own evidence.** Review records, Proof rows, the checks result and the repo's check commands are all files the guard lets the run edit.
- **A run can answer for the owner.** `owner go`, `owner another-round` and `wait clear` check no caller.
- **Several gates are wrong even for an honest run.** The round cap can be cleared by rejecting findings or by committing between reviewers. A Lane that was never decided needs only one reviewer. Two Proofs count as different when one flag differs. A Known-red on `test_round_1` hides a new failure in `test_round_2`. The PR may print PASS for an item that is not verified. The Size count trusts the worktree's own `.gitattributes`. The guard passes an event it cannot parse.
- **Operating gaps.** Two Towers can post one Send tap twice. A crash between claim and dispatch leaves a ticket stuck. No Reviewer score is committed, so the check that guards reviewers passes with nothing to compare.
- **It is slow.** The guard costs about 150 ms on every tool call in every repo. The selftest takes more than nine minutes on two cores.
- **The core knows its adapters by name.** The guard, the entry script, Bootstrap and probes import `ios` and `api` directly, against ADR 0001.

## Solution

- **Honest checkers.** Each gate above is fixed so that it holds what `CONTEXT.md` promises, with a selftest that replays the bypass.
- **Verifier.** A run's `done` becomes a claim. A process the run did not start checks the PR head in a fresh worktree, replays Proofs, dispatches reviewers, and writes a Verification. Only that sets Run status to delivered.
- **Owner token.** Owner verbs are refused without one.
- **Operating.** One Tower at a time; a stuck claim recovers; a committed Reviewer score.
- **Speed.** The guard answers a call that needs no harness rule without loading the harness. The selftest runs its files in parallel.
- **Structure.** One adapter protocol, one core library module, one typed run state.

## User Stories

### Honest checkers

1. As the owner, I want the guard to refuse an event it cannot parse, so that an unknown state looks like a stop.
2. As the owner, I want a session-end hook failure never to exit 1, so that ADR 0004 holds for every hook.
3. As the owner, I want a mistyped adapter name to fail the run, so that the adapter's done gates and the Tap guard never vanish in silence.
4. As the owner, I want `state --set` to refuse a Script-owned key, so that a run cannot set its own status, Lane or review keys.
5. As a run, I want the refusal to name the command that does own the key, so that I can do the right thing.
6. As the owner, I want `done` and `review` to refuse when no Lane was decided, so that an undecided Lane is never treated as quick.
7. As the owner, I want a Lane to only rise within a run, so that a second `lane` call cannot lower full or escalated to quick.
8. As the owner, I want a later review file with no starting commit to be refused, so that no reviewer reaches HEAD across a gap.
9. As the owner, I want the round count to follow commits reviewed, not the order reviewers were recorded, so that committing between reviewers does not hold it at one.
10. As the owner, I want rejecting a finding after the cap not to lift the cap, so that only my answer does.
11. As the owner, I want `done` to refuse while an owner wait or a round cap is open, so that a run cannot finish past a question to me.
12. As the owner, I want a run that hits a Retry cap to be refused by `checks` and `prove` until I answer, so that the cap is more than an exit code.
13. As the owner, I want a Known-red signature to keep the test's name, so that a failure on the base cannot hide a different new failure.
14. As the owner, I want a Known-red disclosure to name the check it discloses, so that the word alone is not enough.
15. As the owner, I want two Proofs that run the same test with different flags to count as the same command, so that each Acceptance item rests on its own evidence.
16. As the owner, I want an `api` Proof to record what it called, and `--evidence` to be a file the run produced on this build, so that neither is a blank cheque.
17. As the owner, I want the PR's `## Proof` to be refused when it prints PASS for an item that is not verified, so that nothing is relabeled.
18. As the owner, I want the Size count to read generated-file rules from the base, so that the run cannot shrink its own diff.
19. As the owner, I want the draft-only rule to cover every route to marking a PR ready or merging it, so that those stay mine.
20. As the owner, I want a retry-pass that names no test to block, and a pending failure to survive a reworded command, so that a Flaky test cannot be shaken off.
21. As a contributor, I want each fix to arrive with a selftest that performs the old bypass and sees it refused, so that it cannot come back.

### Verifier

22. As the owner, I want a run's `done` to be a claim and not a delivery, so that the party that wrote the code never signs it off.
23. As the owner, I want the Verifier to start from the PR head in a fresh worktree, so that nothing in the run folder can sway it.
24. As the owner, I want the Verifier to run the repo's checks from the base's config, so that the run cannot swap the check commands.
25. As the owner, I want the Verification stored outside the repo and the worktree, so that the run has no path to it.
26. As Autopilot, I want to mark a ticket delivered only when a passing Verification exists for the PR's head, so that the Ledger never trusts a state file.
27. As Tower, I want to send a PR-ready notice only on a passing Verification, so that my phone never reports an unverified PR.
28. As the owner of a hand-started run, I want one command to run the Verifier myself, so that I do not need Autopilot.
29. As the owner, I want CI to run the part of the Verifier that needs no model, so that a PR shows a check I did not have to start.
30. As the owner, I want each Proof replayed by its recorded command on the PR head, so that a forged row fails.
31. As the owner, I want a Proof that cannot be replayed listed as Run-attested in the PR, with Review depth raised, so that I know what only the run vouches for.
32. As the owner, I want the Verifier to dispatch the required reviewers itself, so that a review is known to have happened.
33. As the owner, I want the run's own reviews kept as an inner loop, so that most findings are fixed before the Verifier spends tokens.
34. As the owner, I want a failed Verification to send the run back with its findings, counted as a Review round, so that the round cap still applies.
35. As the owner, I want `owner go`, `another-round`, `fix`, `wait clear` and a Waiver refused without an Owner token, so that only I can answer for me.
36. As the owner, I want a Tower tap to mint a single-use Owner token for one verb on one ticket, so that a token cannot be reused.
37. As the owner with no Tower, I want to mint a token from my own terminal, so that hand-started runs still work.
38. As the owner, I want the guard to deny a run's edits to gate files and its use of owner verbs, so that a fallible run is stopped early, even though the Verifier is the boundary.
39. As a Retro, I want Scorecards built from Verifications, so that Grades rest on evidence the run could not write.
40. As the owner, I want every difference between the run's claim and the Verification recorded as an Escape of layer `run`, so that I can see how often a run overstates.
60. As the owner of a Team repo, I want the Verifier to use a config I approved, so that a run cannot swap the check commands in a file git does not track.
61. As the owner, I want the Verifier to decide the test count, `[done] extra` and the adapter gates again, so that deleting a failing test does not pass Verification.

### Operating

41. As the owner, I want a second Tower to refuse to start, so that one Send tap posts once.
42. As the owner, I want Tower to check the sender of a tap and remember its place in the update stream, so that an old or foreign tap does nothing.
43. As Autopilot, I want a ticket left at claimed by a crash to be dispatched or released on the next pass, so that it does not hold a slot forever.
44. As the owner, I want every Run status the code uses to be defined in `CONTEXT.md`, so that the Ledger has no private states.
45. As the owner, I want a dry run to change nothing, terminals included.
46. As the owner, I want the reviewers' scores committed, and `eval check` to fail when a scored reviewer has no score, so that the check means something.
47. As the owner, I want the README to say what has and has not been exercised live, so that it promises only what exists.

### Speed and structure

48. As a user of any repo, I want the guard to answer a call that touches no harness rule in under 40 ms, so that the plugin does not slow sessions outside a harness repo.
49. As the owner, I want the interpreter lookup cached, so that each hook starts one process, not three.
50. As a contributor, I want a selftest that fails when the guard's fast path loads the harness, so that the budget holds.
51. As a contributor, I want CI to run the test files in parallel and print the slowest tests, so that the suite finishes in a third of the time.
52. As a contributor, I want one core library module that siblings import, so that the entry script is no longer passed around as a handle.
53. As a contributor, I want one adapter protocol and a registry, so that a third adapter needs no edit to the core, the guard, Bootstrap or probes.
54. As a contributor, I want the guard's iOS and API rules supplied by their adapters, so that ADR 0001 holds in the hooks.
55. As a contributor, I want run state read through one typed object, so that booleans are booleans and keys are named once.
56. As a contributor, I want the guard importable as a module, so that its rules can be tested without a subprocess.
57. As a contributor, I want the interpreter re-exec, the tracker client and the Keychain lookup written once, so that a fix lands in one place.
58. As a reader, I want code and output to use `CONTEXT.md`'s terms, so that "lesson", "build id" and a non-Diagnosis "verdict" are gone.
59. As a run, I want the build skill short, with detail in references read on demand, so that each run spends fewer tokens on rules it does not need.

## Implementation Decisions

- **Script-owned keys** are a single list in the core. `state --set` refuses them and names the owning command. The list covers status, lane, every review and round key, every waiting key, the investigate and forward-port keys, and the dynamic blocked-item and known-red keys by prefix.
- **Lane** is stored with the rank it was decided at. `lane` may raise it; lowering needs an Owner token.
- **Review chain.** Every review record after a reviewer's first names the commit it starts from, and that commit must be the one that reviewer last covered. The round count is the largest number of distinct commits any required reviewer has covered.
- **Known-red signature** keeps identifiers and digits inside test names and normalises only durations, addresses and line numbers.
- **Proof distinctness** compares the command after the adapter reduces it to the set of tests it selects, where the adapter can; otherwise the normalised argument list without output-only flags.
- **Verifier** is a subcommand of the harness entry script that refuses to run when it detects it is inside the run's session (the session marker the guard already sees). It takes a ticket, finds the PR from the tracker or forge, and never reads the run folder for evidence. It reads the run folder only to learn the claim it is checking.
- **Verification store** lives under the owner's home, next to the Autopilot and Tower state, keyed by repo, ticket and PR head. Each record carries a keyed hash for tamper evidence; the key is in the Keychain. This is evidence of tampering, not the boundary (ADR 0007).
- **Replay.** Each Proof method declares whether it replays. `unit`, `e2e`, `static`, `api` against localhost and `mock:<scenario>` replay. `device`, `tx` and live `probe` do not, and become Run-attested.
- **Verifier reviews** reuse the existing reviewer agents and findings schema, dispatched headless by the Verifier with the same inputs a run gives them.
- **Owner token** is single-use, names one verb and one ticket, expires in 15 minutes, and is stored in the Verification store. Tower mints it on a tap; `harness owner-token` mints it from a terminal that is not the run's session.
- **Guard fast path.** The launcher caches the resolved interpreter by path and modification time. The guard decides, before importing the harness, whether the call is in a harness repo or names a secret-shaped path; if neither, it exits.
- **Adapter protocol** is a typed protocol with every optional hook named once, a registry keyed by adapter name, and a hard failure for an unknown name. Guard rules, session-end actions, Bootstrap detection and CLI registration are hooks on it.
- **Core library module** is introduced by expand–contract: add it and have the entry script re-export; move siblings over in batches; then remove the handle parameter.
- **Run state** becomes a typed object over the same flat file, so the file format does not change.

## Testing Decisions

- A good test here drives the CLI or the hook from outside and asserts on exit code and printed lines, as the existing suite does. It does not import private helpers.
- Seams, highest first: the harness CLI through the shared test support; the guard through a hook event on stdin; Autopilot and Tower through their existing selftests with fake trackers and fake `gh`.
- Every M1 ticket adds a test named for the bypass it closes, which performs the bypass and expects a refusal.
- The Verifier is tested end to end with the existing fake `gh`: a run that forged a review file, a Proof row and a status must fail Verification.
- Prior art: the review-round, guard, run-lock and risk tests; the Autopilot and Tower selftests.
- The guard latency budget is a test that counts imported modules on the fast path, not wall time, so it is stable in CI.

## Out of Scope

- Running the model as a separate OS user or in an OS sandbox (a later milestone; ADR 0007).
- New adapters.
- Auto-merge. The Verifier never marks a PR ready and never merges.
- Rewriting the API adapter's internals beyond what the adapter protocol needs.
- The prose-only rules found in review that need a design of their own: "old code this change newly breaks is not pre-existing", and commit attribution. They get tickets after this track.

## Further Notes

- M1 is worth doing whatever becomes of ADR 0007: those gates are wrong for an honest run too.
- The owner accepted the Verifier as the boundary on 2026-12-26 (ADR 0007).
- Measured on 2026-12-26: guard about 150 ms a call; harness import about 42 ms of it; selftest more than 9 minutes on 2 cores.
