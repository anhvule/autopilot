# Spec: PR lifecycle gaps

**Status:** ready-for-agent

Source roadmap: `docs/plans/2026-12-pr-lifecycle-roadmap.md` (settled decisions Q1–Q16). Vocabulary: `CONTEXT.md`. Architecture: ADR 0001 (shared core + stack adapter), ADR 0002 (goal-first; no staged routers), ADR 0006 (Incident investigation inside the build run).

Ordered delivery: A (Risk and Review depth) → B (Reproduction for `--fix`) → C (Stale base) → D (Docs pass). E (PR watch) and F (Run caps) are specified here but are **built only when their trigger fires** (see Further Notes). One ticket and one draft PR per capability; do not open the next until the prior one's done-when lines pass.

## Problem Statement

A Run ends at a draft PR that the Done checker has passed, but the owner still has four kinds of doubt about that PR, and Autopilot has two blind spots after it:

- **How hard to read it.** The run knows its Lane and the risky areas it touched, but the PR body doesn't say so. The owner reads every diff with the same care, or skims and hopes.
- **Whether a reported bug was ever reproduced.** After the owner reports a problem with `--fix`, the run is told to reproduce it "where you can". Nothing stops a fix with no failing check before it, or a "reproduction" that never failed.
- **Whether the proof still holds on today's base.** The base is fetched once at `init`. A run that waited hours on the owner is reviewed, checked and proven against an old base. If main changed the same files meanwhile, every Proof is stale and nobody is told.
- **Whether the docs moved with the code.** A change to a public surface (an API schema, a command's flags) can land with the README or API docs untouched, and no checker notices.
- **Red CI or a conflict after delivery.** Autopilot watches a delivered PR only for merge. A PR that goes red in CI, or conflicts with a newer main, sits silently until the owner happens to look.
- **Unbounded spend.** Autopilot caps how many runs go at once, not how much one run spends. An Unattended run stuck in a loop can burn tokens and hours with no one told.

## Solution

Four gates in the build harness, built now, and two Autopilot behaviors, built when real runs show the need:

- **A. Risk and Review depth.** Every PR body has a `## Risk` section naming the Lane and every risk area from the run's intent, and a Review depth that a script computes: skim, read the risky files, or read the diff. The run copies the lines the script prints; `pr` and `done` refuse anything else.
- **B. Reproduction for `--fix`.** Recording an owner fix pins the PR head at that moment. The fix's Reproduction must fail on that head and pass on the fixed tree, or be recorded `not-verified` with a reason the Handoff names.
- **C. Stale base.** `done` fetches the base and fails when it is a Stale base: new commits overlap files the run changed, or the merge is not clean. A new `sync` command merges the base in (never a rebase, so the force-push guard is untouched) and makes checks, Proofs and review stale so the usual gates redo them. Conflicts in the run's own files are the run's to resolve; conflicts elsewhere go to the owner. A base that moved without overlap passes, and the PR's Notes say so.
- **D. Docs pass.** An opt-in config maps code globs to doc files. When a watched glob changed and its doc didn't, `done` fails unless the PR body carries a one-line waiver with a reason.
- **E. PR watch** (on trigger). Autopilot checks CI and mergeability of each delivered PR. Red or conflicted moves the ticket to blocked and notifies once. In a second step it sends the run a bounded `--ci` fix turn, at most twice per PR, whose event is visible to Retro but does not lower the Grade.
- **F. Run caps** (on trigger). Per-repo token and wall-clock caps. At either one the run is sent to wait on the owner, the ticket is blocked and the owner notified. The run is never killed; the owner extends the cap or adopts the ticket.

## User Stories

### A. Risk and Review depth

1. As an owner, I want every draft PR to state its Review depth, so that I know whether to skim it, read the risky files, or read the whole diff.
2. As an owner, I want Review depth computed by a script from the Lane and the risk areas, so that I can trust the label the same way I trust the Lane.
3. As an owner, I want a quick-lane PR with no risk areas labeled "skim", so that I don't spend review time where the harness's own review is enough.
4. As an owner, I want a quick-lane PR that touched a risk area labeled "read the risky files" with those files listed, so that I go straight to the part that matters.
5. As an owner, I want every full-lane PR, including escalated and investigate runs, labeled "read the diff", so that a consequential change never reaches me labeled light.
6. As an owner, I want the `## Risk` section to name every risk area from the intent, so that nothing the run flagged disappears between plan and PR.
7. As a run, I want a command that prints the exact `## Risk` lines the checker expects, so that I copy them instead of guessing and failing.
8. As a run, I want `pr` to refuse a body whose Review depth differs from the computed one, so that I can't soften the label.
9. As a run, I want the refusal to name the missing lane, area or depth line, so that I can fix the body in one step.
10. As a Done checker, I want the same `## Risk` rules applied when re-reading the PR body, so that an edit after `pr` cannot drop the section.
11. As a reviewer agent, I want the Lane and risk areas visible in the PR body, so that my review can weigh the risky files.
12. As a Retro, I want Review depth recorded on the Scorecard, so that I can compare Escapes against the depth the owner was told.

### B. Reproduction for `--fix`

13. As an owner, I want a fix I reported to start from a check that failed before the fix, so that I know the run fixed the bug I saw and not a guess at it.
14. As a run, I want recording an owner fix to pin the PR head at that moment, so that "before the fix" is a fixed commit, not whatever HEAD happens to be.
15. As a run, I want `prove --reproduction` to work on a run with an open owner fix, so that I can use the same red-then-green proof Incidents use.
16. As a run, I want the new test carried onto the pinned head automatically, so that the older tree can run a test it didn't have.
17. As an owner, I want a reproduction that passes on the pinned head recorded as `not-verified`, so that a check that never failed is never shown as proof.
18. As an owner, I want `done` to fail when an owner fix has no reproduction proof and no `not-verified` note, so that skipping the step is impossible.
19. As an owner, I want a `not-verified` reproduction named on one line in the Handoff, so that I see which fixes weren't reproduced.
20. As a run, I want `not-verified` with a reason to be accepted, so that a bug that truly can't be reproduced on this machine doesn't block delivery.
21. As a run, I want the build skill's `--fix` step to say this rule plainly, so that I don't read "where you can" as optional.
22. As a run with two owner fixes, I want each fix pinned and reproduced separately, so that one fix's proof can't cover another.
23. As an Incident run, I want my existing Reproduction rules unchanged, so that `--fix` support doesn't change the deployed-ref behavior.

### C. Stale base

24. As an owner, I want `done` to fail when main changed the same files after the run started, so that I never get a PR proven against code that no longer exists.
25. As an owner, I want a base that moved only in other files to pass, so that runs aren't re-proven every time main moves.
26. As an owner, I want the PR's Notes to say how many commits the base moved with no overlap, so that I know the proof is from an older base.
27. As a run, I want the stale-base failure to name the overlapping files or the conflicting paths, so that I know what changed under me.
28. As a run, I want a `sync` command that merges the latest base into my branch, so that I catch up without hand-written git.
29. As an owner, I want `sync` to merge and never rebase, so that the force-push guard and my "owner-asked rebase" rule stay as they are.
30. As a run, I want `sync` to make checks, Proofs and the review stale, so that the usual gates make me redo them on the merged tree.
31. As a reviewer agent, I want only the delta from the merge to need review, so that catching up doesn't mean reviewing the whole change again.
32. As a run, I want to resolve merge conflicts in files I changed myself, so that a conflict I understand doesn't wait on the owner.
33. As an owner, I want a conflict in a file the run didn't change to abort the merge and wait for me, so that the run never decides which side of someone else's code wins.
34. As a run waiting on a base conflict, I want the wait reason to name the files, so that the owner can answer without opening the run folder.
35. As an Unattended run, I want the base conflict to park as an owner wait, so that I never open a dialog.
36. As Autopilot, I want a run parked on a base conflict to show as blocked with its reason, so that the owner is notified as for any other wait.
37. As a Hotfix run, I want stale-base checks to leave the Forward-port's base handling alone, so that the Hotfix route keeps its own rules.

### D. Docs pass

38. As an owner, I want to declare which code paths have which docs, so that the harness knows when a change should move a doc.
39. As an owner, I want `done` to fail when a watched path changed and its doc did not, so that public docs don't drift from code.
40. As a run, I want a one-line `Docs: none needed for <doc path> — <why>` waiver in the PR body, so that a change that truly needs no doc update can still pass.
41. As an owner, I want the waiver to require a reason, so that I can judge it when I read the PR.
42. As an owner of a repo with no docs config, I want nothing to change, so that the gate is opt-in.
43. As an owner running harness-init, I want it to offer the docs config with suggestions from what it found in the repo, so that setting it up is one confirmation.
44. As an owner, I want doctor to fail on a docs config whose globs match nothing or whose doc paths don't exist, so that a typo doesn't silently disable the gate.
45. As a run, I want the docs check measured from the merge base, so that other people's changes merged in by `sync` don't count as mine.

### E. PR watch (on trigger)

46. As an owner, I want Autopilot to tell me when a delivered PR's CI goes red, so that it doesn't sit unnoticed for a day.
47. As an owner, I want Autopilot to tell me when a delivered PR conflicts with its base, so that I can get it caught up before review.
48. As an owner, I want one notice per change of state, not one per Autopilot pass, so that a red PR doesn't spam my phone.
49. As an owner, I want a PR that goes green again to return to delivered, so that the board shows the real state.
50. As an owner, I want merge cleanup to work exactly as before once the PR merges, so that PR watch adds nothing to the happy path.
51. As an owner, I want Autopilot to send the run one `--ci` fix turn when CI goes red or the PR conflicts, so that mechanical failures get fixed without me.
52. As an owner, I want at most two `--ci` turns per PR before it stays blocked, so that a failure the run can't fix can't loop.
53. As a run in `--ci` mode, I want to follow the usual route (reproduce, fix, review the delta, re-prove, `pr`, `done`), so that a CI fix meets the same bar as the original change.
54. As a run in `--ci` mode, I want a conflict to go through `sync`, so that the conflict rules are the same in both places.
55. As a run in `--ci` mode, I want a fix that would change what the PR does to become a blocking clarify question, so that a CI fix never makes a product decision.
56. As an owner, I want a `--ci` fix not to lower the Grade, so that the Grade still measures what I had to catch.
57. As a Retro, I want `ci-fix` events counted on the Scorecard, so that repeated CI-only failures show where local checks miss something CI catches.
58. As Autopilot, I want to send a `--ci` turn only when the run's terminal is idle, so that I never type into a working agent.
59. As an owner, I want PR watch to ignore PRs the harness didn't deliver, so that Autopilot never touches my own branches.
60. As an owner, I want Autopilot never to mark a PR ready or merge it, so that delivery still stops at a draft.

### F. Run caps (on trigger)

61. As an owner, I want each repo to have a token cap per run, so that one stuck run can't consume my quota.
62. As an owner, I want each repo to have a wall-clock cap per run, so that a run that's alive but not progressing is noticed.
63. As an owner, I want default caps computed from my Scorecards, so that the limits fit how my runs actually behave.
64. As an owner, I want `autopilot check` to show the caps in force, so that I know them before starting the loop.
65. As Autopilot, I want to count a running run's tokens on each pass, so that the cap acts during the run, not after.
66. As an owner, I want a capped run sent to wait on me and the ticket blocked with "run cap: tokens|hours", so that I decide what happens.
67. As an owner, I want a capped run never killed, so that its worktree, run folder and context survive for me to inspect.
68. As an owner, I want to extend a ticket's cap with one command, so that a legitimately big run can continue.
69. As an owner, I want an adopted run counted but not capped, so that a run I'm driving myself is never paused under me.
70. As an owner, I want one notice when a cap is hit, so that the cap is visible without noise.

## Implementation Decisions

### Shared

- All new rules are checkers that exit non-zero, in the existing PASS/FAIL gate list of the Done checker. Refusals name the exact missing or wrong line.
- New vocabulary (Stale base, Review depth, PR watch, Run cap) is added to the glossary by the PR that builds each capability, not before.
- No change to the draft-only rule, the force-push guard or the main-tree tripwire.

### A. Risk and Review depth

- Review depth is a pure function of state the run already has: the Lane (including escalated and investigate) and the risk-area names from the intent's `Risk areas:` line, plus the run's changed files for the "read the risky files" list.
  - quick, no areas → `skim`
  - quick, any area → `read the risky files` plus the list of changed files the script attributes to those areas
  - full → `read the diff`
- A new subcommand (proposed name `risk`) prints the required `## Risk` lines. The PR-body checker shared by `pr` and `done` gains a `## Risk` requirement: a lane line, one line per risk area, and a `Review depth:` line equal to the computed value.
- The PR-body format reference documents the section. The Forward-port body follows the same rule.
- The Scorecard records the computed Review depth.

### B. Reproduction for `--fix`

- Minting an owner `fix` token pins the PR head at that moment, one per fix, in the Verification store and not in run state (ticket 03, 2026-12-28). The Verifier runs each Reproduction on both commits.
- The reproduction argument check, today limited to investigate runs, also accepts a run with an open owner fix. Its "before" tree is the pinned head instead of the deployed ref; test files are carried onto it by the existing carry mechanism.
- Outcomes reuse the Incident rules: fails before and passes after → pass; passes before → `not-verified` ("did not reproduce before the fix"); no command → `not-verified` with a note.
- A new done gate: every open owner fix has a reproduction proof or a `not-verified` with a note, and the Handoff names each `not-verified` one on one line.
- Incident behavior (deployed ref, Forward-port) is unchanged.

### C. Stale base

- At `done`, the base is fetched from the configured remote. Stale base = the new base commits since the merge base touch any file the run changed, or a trial merge reports conflicts.
- Not stale but moved → a done gate requires the PR's `## Notes` to contain `Base moved <n> commits, no overlap`.
- A new subcommand (proposed name `sync`) merges the remote base into the run branch with a merge commit. After a successful merge it updates the recorded base and marks checks, Proofs and reviews as belonging to an older build, so the existing staleness gates make the run redo them. Review of the merge covers only the merge delta.
- Conflict policy: if every conflicted path is a file the run changed, the merge is left in progress for the run to resolve and commit. If any conflicted path is outside the run's changed files, the merge is aborted and the run is moved to an owner wait whose reason names those paths.
- Changed-file sets are always measured from the merge base, matching how flaky-test attribution already works.
- Hotfix and Forward-port branches keep their own base rules; `sync` refuses on them.

### D. Docs pass

- A new optional config section maps code globs to doc paths. Absent section → gate passes.
- Gate: for each watched glob matched by the run's changed files (from the merge base), its doc path must also be changed, unless the PR body's `## Notes` has a line `Docs: none needed for <doc path> — <reason>` with a non-empty reason, one line for each such doc. `pr`, `done` and the Verifier all ask (ticket 06). The line per doc is the overseer's default, 2026-12-28: the owner did not answer the question.
- Bootstrap offers the section with suggestions from repo inspection (for example an OpenAPI file or a README); doctor validates that every glob matches at least one file at base and every doc path exists.

### E. PR watch (on trigger)

- Autopilot's dependency interface gains one method returning a delivered PR's health: `green`, `red` (with the failing check names) or `conflicted`. The real implementation reads `gh pr view` status checks and mergeability.
- Run status gains transitions `delivered → blocked` (reason `CI red: <check>` or `conflicts with <base>`) and back to `delivered` on green. Notices fire once per transition through the existing notify path and Tower.
- Step 2: when blocked for CI or conflict and the terminal is idle, Autopilot sends `/harness:build <T> --ci` and increments a per-PR counter in the Ledger. At two attempts without green it sends nothing more.
- `--ci` is a new build mode. It records a `ci-fix` event. The grading function ignores `ci-fix`; the Scorecard and Retro count it. A conflict in `--ci` uses `sync`. A fix that would change behavior is a blocking clarify question.
- Only PRs with a Ledger record from a harness run are watched.

### F. Run caps (on trigger)

- Per-repo config gains token and hour caps; defaults are derived from existing Scorecards (about 3× the median tokens per run; 4 hours) and shown by `autopilot check`.
- Autopilot's dependency interface gains one method returning a run's usage so far (tokens from the existing transcript counter, and dispatch time).
- At either cap Autopilot sends the run an owner wait with reason `run cap: tokens|hours`, sets status blocked, and notifies once. It never closes the terminal.
- A new Autopilot subcommand (proposed `extend <T> --tokens <n> | --hours <n>`) raises a ticket's cap in the Ledger. Adopted runs are counted, not capped.

## Testing Decisions

- A good test drives the system from its outside: it runs harness commands or an Autopilot pass and asserts exit codes, printed gate lines, run state, Ledger status, what was sent to the terminal and what was notified. It never calls internal helpers or asserts on private data shapes.
- **Seam 1: the harness CLI on a throwaway repo.** The shared test fixture builds a temp main checkout with a bare origin, a harness config, a contract and the fake `gh`. Tests run `init → lane → prove → review → pr → done` as subprocesses, as the existing lifecycle tests do.
  - A: choose the lane with `lane --touches`, write `Risk areas:`, and assert `pr`/`done` refuse a missing section, a missing area and a softened depth, and accept the printed lines.
  - B: record an owner fix, prove a reproduction that fails on the pinned head and passes after; one that passes before becomes `not-verified`; `done` fails with no reproduction proof.
  - C: after `init`, push commits to the bare origin from the main checkout. Cases: overlap (fails), elsewhere (passes, Notes line required), conflict in the run's file (merge left for the run), conflict elsewhere (merge aborted, owner wait). After `sync`, the old Proofs read as stale.
  - D: add the docs section to the fixture config; a watched change without its doc fails; the waiver with a reason passes; an empty reason fails; no section passes.
  - The `ci-fix` event's exclusion from the Grade is tested here, through the scorecard, like the existing learning tests.
- **Seam 2: the Autopilot loop with fake dependencies.** The Autopilot self-test's fake dependency object gains the two new methods (PR health, run usage). Tests run passes and assert status transitions, single notices, the `--ci` send, the two-attempt limit, cap blocking and that the terminal is never closed.
- **One fake extended:** the fake `gh` answers `pr view` with status checks and mergeability from its state file.
- Prior art: the lifecycle and rules tests for the harness CLI; the forward-port and hotfix tests for reproduction on an older tree; the flaky tests for merge-base attribution; the Autopilot loop tests for status transitions and once-per-episode notices.
- Every change ends with the plugin self-test passing.

## Out of Scope

- Rebasing run branches, or loosening the force-push guard.
- Marking PRs ready, merging, or auto-merge chains.
- Answering human review comments on the PR.
- Watching PRs the harness didn't deliver.
- Checking what a doc says, or generating docs.
- Routing `--fix` into the Incident investigate route, or a Diagnosis for `--fix`.
- Risk scoring beyond Lane and risk areas; changing how the Lane is chosen.
- Caps on money, per-step budgets, or caps on adopted runs.
- Clickable clarify answers in Tower (parked).
- A reusable worktree pool; overnight goal loops with no ticket.

## Further Notes

- **Triggers for E and F.** Build E only after a delivered PR sat red or conflicted for more than 24 hours before the owner noticed; record that PR and the gap in the ticket. Build F only after one run's Scorecard shows more than 2× the median tokens per run in its repo. Until then, E and F stay specified here and unbuilt.
- **Order within E.** Ship the notify-only step first; the `--ci` turn is a second ticket.
- **Proposed names** (`risk`, `sync`, `fix_from_sha`, `--ci`, `extend`) are suggestions; each capability's ticket may rename them, and the glossary records the final ones.
- The idea for this track came from comparing the harness with a public walkthrough of another workflow that rebases before review, labels PR risk, watches PRs until merge and caps long-running loops. The decisions above adapt those ideas to the harness's rules (merge not rebase, script-decided labels, draft-only delivery, owner decides product questions).
