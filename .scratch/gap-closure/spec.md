# Spec: Closing the gaps found on 2026-12-03

**Status:** ready-for-agent

Source plan: `docs/plans/2026-12-gap-closure.md` (settled decisions Q1–Q14), from the gap analysis `docs/2026-12-gap-analysis.md` checked at `main` @ `343ae50`. Vocabulary: `CONTEXT.md`. Architecture: ADR 0001 (shared core + stack adapter), ADR 0002 (goal-first; no staged routers), ADR 0004 (hooks need Python 3.11+ and fail closed), ADR 0005 (proofs belong to a build fingerprint). Tickets: `.scratch/gap-closure/issues/01`–`09`.

## Problem Statement

The harness presents several things as working that are not. On a Mac whose `python3` is the system 3.9, the guard hook crashes on import with exit 1, and Claude Code lets every guarded call through. So the secret, draft-only, main-tree and tap guards are silently off. An API run can reach DONE with a breaking contract change, or without ever running the contract diff, because the diff is not a done gate and sees only paths, methods and status codes. The test suite is not green on macOS, the repo's own done bar. Stopping a dead server's process group raises an unhandled error, and one test depends on port 8800 being free.

Beyond the defects, roadmap capabilities 2 and 3 are still open. Committing an already-proven tree throws away every proof because the build id is HEAD. An iOS test run whose count cannot be read is not reliably a failure. Arming a tx proof lifts the tap guard for 15 minutes instead of one tap, and taps sent from the shell bypass it entirely. Nothing stops a run from deleting tests to get green. The hub has no break-it pass before a contract goes READY.

## Solution

Fix the defects first, then finish the roadmap, in nine tickets that each end as one draft PR.

- Hooks run through a launcher that finds Python 3.11+. With none, or on any failure of the guard itself, the call is refused with a clear message.
- The suite is green on macOS: a dead process group counts as stopped, and tests use ports they find free.
- The contract diff compares schemas (fields, types, required inputs, enum values). On API repos with OpenAPI, `harness done` requires a diff for the final build and fails on any breaking change that is not a **declared break** in the ticket contract.
- Proofs belong to a **build fingerprint** (a content hash of the built tree plus adapter inputs), so a commit that does not change the tree keeps its proofs.
- On iOS, zero or unreadable test counts fail.
- One arming allows one value-moving tap, and shell tap tools are always refused during an iOS run.
- A done gate refuses a lower test count than base unless the contract declares the removal. The build skill states I6 and I7.
- The hub can run one **break-it pass** whose findings each need a **disposition** before `spec-check` accepts READY.

Success is measured by checker exit codes and selftests, not prose.

## User Stories

1. As an owner, I want the roadmap, gap analysis, this plan and its ADRs on `main` (the planning branch's own PR, not a ticket), so that every run and reviewer reads the same source of truth.
2. As an owner, I want the guard to refuse calls when it cannot start, so that a broken guard never looks like a passing one.
3. As an owner on a Mac whose `python3` is 3.9, I want the hooks to find a Python 3.11+ installed under a versioned name or through `uv`, so that the guard works without changing my system Python.
4. As an owner with no Python 3.11+ at all, I want every guarded call refused with one line telling me to install it, so that I know why and what to do.
5. As an owner, I want any exception inside the guard to refuse the call (exit 2), so that a guard bug cannot open a hole.
6. As an owner, I want the SessionEnd hook to log, not block, when no suitable Python exists, so that closing a session never hangs on a missing interpreter.
7. As an owner, I want `harness doctor` to name the interpreter the hooks will use, so that I can check the setup before a run.
8. As an owner, I want the existing guard behaviour unchanged when Python 3.11+ is present, so that the fix adds no new refusals.
9. As a run on macOS, I want stopping a server whose process already exited to count as stopped, so that a restart does not crash.
10. As an owner, I want no test to depend on ports 8800 or 9300 being free, so that another local app cannot fail the suite.
11. As an owner, I want `python3 selftest.py` to pass with no failures on macOS with Python 3.12, so that "green" is the real done bar again.
12. As an API reviewer, I want a removed response field reported as breaking, so that clients relying on it are protected.
13. As an API reviewer, I want a changed field type, in a request or a response, reported as breaking, so that type drift cannot slip through.
14. As an API reviewer, I want a newly required request field or parameter reported as breaking, so that existing callers are not rejected.
15. As an API reviewer, I want a removed enum value reported as breaking, so that clients sending or expecting it are protected.
16. As an API reviewer, I want added optional fields, added enum values and added endpoints in the changelog only, so that compatible growth does not block a run.
17. As an API reviewer, I want each breaking entry in one stable line (method, path, location, field, kind), so that a ticket contract can quote it exactly.
18. As an API reviewer, I want a `$ref` to another file reported as "not compared", so that an unchecked part of the contract is never presented as safe.
19. As a done checker on an API repo with OpenAPI, I want a contract diff for the final build to be required, so that a run cannot skip the diff.
20. As a done checker, I want any breaking entry that is not a declared break to fail `harness done` and be named, so that silent contract breaks never reach a draft PR.
21. As a ticket author, I want to list intended breaks under `## Breaking changes` in the ticket contract, so that a deliberate break can ship without a manual override.
22. As an owner, I want a declared break that never shows up in the diff to be a warning, not a failure, so that an over-cautious contract does not block a run.
23. As an owner, I want declared breaks listed in the handoff, so that I see every contract break before merging.
24. As an owner of a repo with no OpenAPI configured, I want the contract gate skipped and saying so, so that non-OpenAPI backends are not blocked.
25. As a run, I want a proof to keep counting when I commit exactly the tree I proved, so that committing never forces a rebuild.
26. As a done checker, I want any change to a tracked file to make proofs stale, so that a proof always describes the shipped tree.
27. As an iOS run, I want a change of scheme, destination or Xcode version to make proofs stale, so that a proof on one simulator is not reused on another.
28. As a stack adapter author, I want an optional hook to add inputs to the build fingerprint, so that stack-specific build inputs count without core changes.
29. As an owner of a generic or API repo, I want adapters without that hook to work unchanged, so that the fingerprint change costs them nothing.
30. As an owner, I want no path ignore list in the fingerprint, so that a wrong pattern can never keep a stale proof.
31. As an owner, I want run folders created before the change to read as stale, so that no proof is trusted under the old meaning of "build".
32. As an iOS run, I want "Executed 0 tests" to fail, so that a green empty run cannot pass.
33. As an iOS run, I want test output with no recognisable count to fail, so that a changed log format cannot hide an empty run.
34. As an iOS run using Swift Testing, I want its summary counted, so that a real Swift Testing pass is not refused.
35. As an owner, I want the design, media and tx gates to keep failing in their failing cases, so that iOS depth work does not weaken them.
36. As an owner, I want one tx arming to let through exactly one value-moving tap, so that each money-moving action is a deliberate step.
37. As an owner, I want a second tap after the armed one refused until I arm again, so that a flow cannot drift into extra value-moving taps.
38. As an owner, I want arming to expire after 15 minutes even if unused, so that a forgotten arming does not stay open.
39. As an owner, I want each arming and each consumed tap written to the journal, so that I can audit value-moving actions.
40. As an owner, I want shell tap tools (`axe`, `idb ui`, `cliclick`, `osascript` clicks) refused during an iOS run, armed or not, so that the UI driver is the only way to tap and the tap guard cannot be bypassed.
41. As an owner of a non-iOS run, I want those same shell commands untouched, so that the block applies only where it protects something.
42. As an owner, I want `harness done` to fail when the final build has fewer tests than base, so that a run cannot delete tests to get green.
43. As a ticket author, I want to declare a deliberate test removal with a reason under `## Removed tests`, so that legitimate removals are allowed and visible.
44. As an owner, I want declared test removals listed in the handoff, so that I review every one.
45. As an owner, I want the gate to say so when an adapter cannot count tests, so that an uncountable suite never passes silently.
46. As a run, I want the build skill to state I6 (never weaken, skip or delete a test to get green) and I7 (never fabricate a result, proof or output), so that the rules are in front of me while I work.
47. As a hub owner, I want one break-it pass on a ticket contract, run from the owner's stance and a partner team's stance, so that a contract is challenged before it leaves the hub.
48. As a hub owner, I want findings recorded in one table with id, stance, finding, disposition and reason, so that the review is durable and checkable.
49. As a hub owner, I want each finding to need a disposition (fixed, asked, rejected with reason, or handed), so that no finding is quietly dropped.
50. As a hub owner, I want `spec-check` to refuse READY while any finding is undecided or rejected without a reason, so that the rule is a checker, not a habit.
51. As a hub owner, I want `spec-check` to accept READY once every finding has a valid disposition, so that a finished review does not block.
52. As a hub owner, I want contracts without a break-it record unaffected, so that break-it is not forced on every task kind.
53. As a maintainer, I want one critic agent with the stance passed in, so that there is one prompt to maintain.

## Implementation Decisions

- **Hook launcher (ADR 0004).** A small launcher in front of every hook resolves an interpreter in order: `python3.13`, `python3.12`, `python3.11`, `python3` if it is 3.11+, then `uv python find '>=3.11'`. With none, the guard path exits 2 with one line; the SessionEnd path exits 0 and logs. The hooks configuration calls the launcher instead of `python3` directly.
- **Guard fails closed.** The guard wraps its whole body, imports included. Any exception becomes exit 2 with the error text. Exit 1 is never used.
- **Doctor.** `harness doctor` reports the interpreter the launcher would pick, using the same resolution code.
- **Dead process groups.** The API adapter's stop path treats a permission error from signalling a process group the same as "no such process": already stopped.
- **Contract differ.** The OpenAPI differ walks request bodies, parameters and response schemas per operation and status. Breaking kinds: field removed (response), type changed, newly required (request field or parameter), enum value removed. Compatible kinds go to the changelog. `$ref` resolves within the same document; a `$ref` to another file is reported as not compared. JSON only. No `oasdiff`, no YAML, no booting the base branch. Each breaking entry has a stable one-line form: method, path, location, field, kind.
- **Contract artifacts are stamped.** The contract-diff artifacts record the build fingerprint they ran against.
- **API done gate.** The API adapter gains a `done_gates` hook, called by the core like iOS's. It applies only when OpenAPI is configured for the repo. It fails if there is no diff for the final fingerprint, or if any breaking entry is not matched exactly by a line under the contract's `## Breaking changes`. Declared but absent entries are warnings. Declared breaks are listed in the handoff.
- **Ticket contract format.** Two optional sections are added and documented in the ticket contract reference: `## Breaking changes` (one breaking entry per line, in the differ's form) and `## Removed tests` (count or names, with a reason).
- **Build fingerprint (ADR 0005).** The core's build id becomes a content hash. A clean tree uses the tree object of HEAD; a dirty tree is hashed through a temporary index, so committed and uncommitted copies of the same files match. An optional adapter hook, `fingerprint_extra(run)`, returns extra inputs to mix in; iOS returns scheme, destination and Xcode version. Every consumer of the build id (checks, proofs, reviews, contract artifacts) follows unchanged. No ignore list. Old ids are not migrated; they read as stale.
- **iOS test count.** The iOS adapter's default count patterns cover XCTest and Swift Testing summaries; the config key stays overridable. A count of 0 and an unreadable count both fail the checks step.
- **One-shot tx arming.** Run state gains a consumable arming. When the guard allows a value-moving tap under an arming, it clears the arming in the same step and writes a journal line. The 15-minute ceiling stays.
- **Shell tap block.** While the working directory belongs to an iOS run, the guard refuses Bash commands that invoke `axe`, `idb ui`, `cliclick`, or `osascript` with a click, armed or not. The refusal message points to the UI driver.
- **I6 gate.** A core done gate compares the adapter's test count at the final fingerprint with the count at the base commit. Lower fails unless `## Removed tests` declares the drop with a reason. An adapter that cannot count reports that, and the gate does not pass silently. I6 and I7 are added to the build skill's rules.
- **Break-it.** One new critic agent definition takes a stance (owner or partner) and a ticket contract, and returns findings. The hub skill runs it twice and writes `break-it.md` in the task folder: a table of id, stance, finding, disposition, reason. `spec-check` reads that file when it exists: an empty disposition, or "rejected" with an empty reason, refuses READY.

## Testing Decisions

- **What a good test is:** it drives the harness the way Claude Code or the owner does and asserts on exit codes, printed gate lines and files written to the run folder. It never asserts on internal functions or data shapes that a refactor could change.
- **Test point A, the hook command.** Run the command line from the hooks configuration with tool-call JSON on stdin; assert exit 0 or 2 and the message. This extends the existing `Repo.guard` fixture so a test can set `PATH`, with fake `python3` / `python3.x` scripts reporting chosen versions. Covers tickets 02 and 07. Prior art: `tests/test_guard.py`, including the Tower Slack-send arming tests (a one-shot gate already tested this way).
- **Test point B, the harness CLI on the `Repo` fixture**, with `harness done` as the final judge. Covers tickets 01, 03, 04, 05, 06 and 08. Prior art:
  - `tests/test_harness.py`, for a full quick run reaching done.
  - `tests/test_api.py` contract-diff tests, which serve an OpenAPI file through `fake_api_server --openapi-file` and pass a base file.
  - `tests/test_ios.py` with `fake_simctl`.
  - Fake test commands that print a chosen count.
- **Test point C, `spec-check` on a hub fixture.** Covers ticket 09. Prior art: `tests/test_spec.py`.
- **One lower-level test:** ticket 01 also calls the API stop path with the process-group signal patched to raise a permission error, because the real failure only happens on macOS.
- Each ticket's acceptance items name the cases; every ticket ends with `python3 selftest.py` passing on Python 3.11+.

## Out of Scope

- Coordinators (waking the hub for a waiting run's question), `agent: retry`, and unblock states other than `completed`: on the watch list.
- Security, privacy and analytics lenses; second brain; review-kit packs beyond what the checker needs.
- `oasdiff`, YAML OpenAPI, booting the base branch to generate its spec.
- A path ignore list for the build fingerprint; migrating old run folders.
- A scan for newly added skip markers; any automated check for I7.
- Simulator slot pool, OTA and perf skills, staged routers (ADR 0002), auto-merge chains, Codex adapters, hub-level retro.
- Every other Deferred or Missing row in the gap analysis (blueprint parity).

## Further Notes

- Ticket 01 (green suite) goes first: every ticket's done bar is `python3 selftest.py`, which fails on macOS until it lands. Ticket 02 (hook launcher) follows, because until then the safety hooks may be off on any machine whose `python3` is older than 3.11. After 01, tickets 02, 03, 05 and 06 can run in parallel. 04 waits for 03. 07 waits for 02, since both change the guard. 08 waits for 04 and reuses its declared-in-contract check. 09 waits for 04 and 06, following the roadmap's order rather than a code dependency.
- This spec closes roadmap capability 1 (with 03–04), capability 2 (with 05–06) and capability 3 (with 09). The roadmap's stop condition then applies: further work needs a new grilling.
- After the planning-docs PR merges, the owner deletes the untracked tickets 06–08 under `.scratch/deferred-capabilities/issues/` in the main checkout; tickets 05, 06 and 09 here replace them.
