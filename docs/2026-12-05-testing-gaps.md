# Gap document: testing and proof in autopilot

Date: 2026-12-05 · Checked against: `origin/main` @ `b52207d` · Evidence run: JAC-6 on Spendly, [anhvule/Spendly#1](https://github.com/anhvule/Spendly/pull/1)

This document covers only how autopilot tests and proves a change. It is based on the first live iOS run (JAC-6) and the owner's review of its PR. Process, setup and intake gaps from the same run are in [2026-12-05-jac-6-run-gaps.md](2026-12-05-jac-6-run-gaps.md). Where a gap there is about testing, it is restated here with more detail.

## 1. Verdict

Autopilot's testing **caught real bugs, but let the most important one through, and proved less than its done checker claimed.**

- **Worked:** unit proofs tied to a build fingerprint, the zero-tests gate, review before verify (4 serious bugs found before proof), and a final full checks run that caught a flaky UI test the author's focused runs had passed.
- **Failed:**
  - A bug that could save the wrong amount shipped, rated P3 by both reviewers.
  - The main user flow (add, edit and delete against the total) was never tested.
  - The test-count regex didn't match real Xcode 27 output.
  - `done` passed the first time with the acceptance item that most needed proof left at `not-verified`, and no automated substitute.

All of these were found by the owner's review, not by autopilot. The run's grade fell from B to C.

## 2. How this was checked

- Read the JAC-6 run folder (`journal.md`, `verify/`, `reports/`, `logs/check-test.log`, `scorecard.json`) and the PR's 6 commits.
- Fixed the owner's findings in PR #1, which reproduced the flaky UI test and the `harness pr` path bug.
- Checked every gap below against `origin/main` with `git show origin/main:<file>`, because the checkout used for the run was 119 commits behind.
- **Not checked:** any iOS project other than Spendly, or Xcode versions other than 27.2.

## 3. What happened in JAC-6

| Step | What autopilot did | What it missed |
|---|---|---|
| Plan | A1/A2 `unit`, A3 `static`, A4 `device` | Didn't ask for a simulator UI test for A4's flow, which XCUITest could cover |
| Review (2 rounds) | Found and fixed 4 P2s | Rated the misleading amount hint P3; the owner showed it turns `1,234.56` into $123,456 |
| Checks | Build + tests passed; the count regex was fixed mid-run with the owner's OK | The template's empty placeholder tests counted toward "tests ran" |
| Proof | A1 and A2 proven with the same command (the whole `MonthTotalTests` suite) | A4 left `not-verified` with only a launch screenshot as simulator evidence |
| Owner review | — | Found the hint bug, the untested flow, a hidden accessibility id and pasted invisible characters |
| Fix round | New UI test passed alone | Failed on the full parallel run; caught only by `harness checks` |

## 4. Gaps

**Priority:** **P1** let a user-facing defect ship or made a proof claim false · **P2** reduced proof depth or wasted owner time · **P3** friction.
**Size:** S (under a day), M (a few days), L (a week or more).

### 4.1 Review severity

| ID | Gap | Evidence (main) | Done when | P | Size |
|---|---|---|---|---|---|
| T1 | **Wrong saved data is not called out in the severity scale.** "P1 wrong or unsafe behavior a user would hit" was read as crashes and broken screens. Both reviewers filed a hint that leads users to save 100× the amount as P3 wording polish, so no fix round opened. | `skills/build/references/run-files.md:53`; `agents/code-reviewer.md`, `agents/fresh-eyes-reviewer.md` have no data-integrity rule; JAC-6 R4-F1, R5-F1 | The scale says: any path where a user following the UI saves or shows a wrong amount, date or record is at least P2. Both reviewer files repeat it. A replay of JAC-6 R4-F1 is filed P2. | P1 | S |
| T2 | **Escapes don't become review checks automatically.** Spendly's `review-checks.md` is empty because the owner gave no past bugs at `harness-init`. This escape is exactly what a check is for. | `Spendly/.harness/review-checks.md` (empty); JAC-6 owner change-request | When `harness owner … change-request --layer review` is recorded, `done` (or the retro) drafts an RC for the owner to accept. For this run: "Trigger: user-facing copy that tells users how to type a value. Check: following the copy literally produces the intended value." | P2 | S |

### 4.2 Test planning

| ID | Gap | Evidence (main) | Done when | P | Size |
|---|---|---|---|---|---|
| T3 | **A `device` item gets no automated companion.** The plan reviewer checks that each method *can* prove its item, but not whether a simulator test could prove most of a device item first. A4's flow (save an expense → total updates) was never exercised until the owner asked. | `agents/plan-reviewer.md:15`; JAC-6 `intent.md` step 5 (manual look only) | The plan reviewer files a P2 when a `device` item's behaviour could be driven by an XCUITest, and the plan adds one. Its result is recorded as companion evidence on the device item. | P1 | S |
| T4 | **iOS has no mapping for the `e2e` method.** `ios.md` describes driving the UI through a probe agent (mobilebuildmcp) and AXe, but never says that an XCUITest run by `xcodebuild` is a valid `e2e` proof. Without a UI driver, the run had nothing to fall back on. | `skills/build/references/ios.md` (no XCUITest or e2e mention) | `ios.md` says: an XCUITest proves `e2e` via `prove --cmd "xcodebuild test-without-building … -only-testing:<UITests>/<Class>/<test>"`. The UI driver is for exploring screens, not required for proof. | P2 | S |
| T5 | **UI tests have no isolation convention.** The run invented `-uiTestingInMemoryStore` and pinned `-AppleLocale` so figures didn't depend on the simulator's data and region. Without that, a UI test asserting `$12.50` fails on any machine with existing entries or a non-US region. | JAC-6 commit `8d8ec4c` | `ios.md` names the pattern: a DEBUG-only launch argument for an empty in-memory store, plus a fixed locale, and `harness-init` notes when the app has neither. | P3 | S |

### 4.3 Test counting and checks

| ID | Gap | Evidence (main) | Done when | P | Size |
|---|---|---|---|---|---|
| T6 | **The iOS test-count regex still misses real Xcode 27 output.** Main's default matches `Executed N tests` or `Test run with N tests`. The real JAC-6 log has neither, only `Test case '…' passed on '…'` lines. Main's tests use hand-typed strings, not captured output. | `skills/build/scripts/adapters/ios.py:200`; `tests/test_ios.py:1029-1033`; `Spendly/task/JAC-6/logs/check-test.log` | A fixture captured from a real Xcode 27 `test-without-building` run (unit + UI tests, parallel clones) is in `tests/fixtures/ios/`, and the default regex counts it correctly. | P1 | S |
| T7 | **Doctor's base round trip passed with the regex that later counted nothing.** The doctor ran tests on base with `Executed (\d+) tests?` and reported PASS. In the run, the same regex was found not to match. Either doctor counted different output or didn't enforce the count. | Doctor output at setup; JAC-6 journal 14:16 | Doctor saves the round-trip log and prints the count it captured. A capture of 0, or no match, is a FAIL. | P2 | S |
| T8 | **Placeholder tests count as tests.** The template's empty `testExample()` passes and counts toward "tests ran", so a base with only template tests clears the zero-tests gate. | JAC-6 `check-test.log` lines for `SpendlyUITests.testExample()` | `doctor` and `checks` list tests whose bodies are empty or template-named (`testExample`, `example()`) as a warning, and the build skill says to replace or delete them in the first run that touches the target. | P3 | S |
| T9 | **A new test isn't run the way checks will run it.** The new UI test passed in focused runs (`-only-testing`) and failed on the full suite, where Xcode runs tests on parallel simulator clones. It was caught only because checks run the full suite last. | JAC-6 fix round; `check-test.log` "Clone 1 of harness-JAC-6" | The build skill says: a newly added UI test is run twice in the full suite configuration before review. `checks` reports the clone count, so a failure that only appears on clones is labelled. | P2 | S |
| T10 | **A flaky test can pass on its free retry.** Main classifies failures and gives `ENV_FLAKY` one free retry. A test that fails once and passes once is a flaky test, not an environment problem, and should be reported, not absorbed. | `skills/build/scripts/harness.py:935-1012` | A retry that turns a test failure into a pass records the test name as flaky in the journal and the handoff. `done` lists it. | P2 | M |
| T11 | **Slow template tests cost every checks run.** The template `testLaunchPerformance` takes ~46 s per run and proves nothing about the change. | JAC-6 `check-test.log` | `checks` reports the slowest tests, and the handoff mentions any over 30 s that the run didn't add. | P3 | S |

### 4.4 Proof

| ID | Gap | Evidence (main) | Done when | P | Size |
|---|---|---|---|---|---|
| T12 | **One command proved two items.** A1 and A2 were proven by the same `-only-testing:SpendlyTests/MonthTotalTests` run. If the A2 tests were deleted, A2 would still pass. | `Spendly/task/JAC-6/verify/proofs.jsonl` | `prove` refuses a `--cmd` already used by another item at the same build, unless the command names the item's own tests (for example `-only-testing:…/excludesIncome`). | P2 | S |
| T13 | **`static` proofs aren't checked.** A3's note cites `ContentView.swift:45`, but nothing checks that the cited line exists at the proven build or contains what the note says. | `harness.py` `prove` (static accepts any `--note`) | `prove --method static` requires at least one `path:line`, checks it exists at the build, and stores the line's text with the proof. | P3 | S |
| T14 | **Migration items have no automated proof.** Deleting the template store at launch (a data-loss path) was checked once by hand in the simulator. A later change could break it unnoticed. | JAC-6 `verify/sim/upgrade-check.txt` | When the lane touches `migration`, the plan must include an automated test of the upgrade path, or record `not-verified` with a reason. | P2 | M |
| T15 | **Device items aren't tracked after the PR.** A4's real-phone steps live only in `handoff.md`, and nothing records the owner's result. | `harness.py` has no owner device-result command | `harness owner <T> device-result A4 pass|fail --note …` records it, the PR body's Proof line updates, and `task-status` lists PRs with device items still owed. | P2 | S |

### 4.5 Tooling bugs found while testing

| ID | Gap | Evidence (main) | Done when | P | Size |
|---|---|---|---|---|---|
| T16 | **`harness pr` with a relative `--body-file` fails on update.** It reads the file relative to the caller's directory, then runs `gh pr edit --body-file` inside the worktree, where the relative path doesn't exist. The push happens first, so the branch updates while the PR body doesn't. | `skills/build/scripts/harness.py:1608`, `:1618`, `:1624` (`cwd=r.root`) | `harness pr` resolves `--body-file` to an absolute path before calling `gh`. A test covers a relative path. | P2 | S |
| T17 | **The Linear client's own tests are all fixtures.** Its docstring says "NOT yet exercised against live Linear." JAC-6 exercised one read (an issue by id); `candidates()` and `mark_started()` still haven't run against the real API. | `autopilot/autopilot.py:99`; `tests/fixtures/linear/*.json` (hand-made) | One recorded real response for each query is added as a fixture, and `autopilot check --live` runs the read-only queries against the owner's account. | P3 | S |

## 5. What worked (keep)

- **Review before verify:** code review found four real bugs that unit proofs would have missed. Store paths with encoded characters, a stale date after midnight, digits in other scripts, and rounding on edit.
- **The final full checks run:** it ran the whole suite on clean code and caught the flaky test the author's focused runs had passed.
- **Proofs tied to a build:** every later commit forced A1–A3 to be proven again on `168d8c5`.
- **Review must cover HEAD:** each test-only commit needed its own review, and those reviews found the weak income assertion and the swipe flake risk.
- **Honest `not-verified`:** A4 was never relabelled as passed.

## 6. Suggested order

1. **T1, T3, T6** (P1, S): the severity rule, a simulator companion for device items, and a real Xcode 27 fixture. Together these would have caught everything the owner found in JAC-6.
2. **T4, T9, T12, T16** (P2, S): small changes that make iOS proofs honest and repeatable.
3. **T2, T7, T10, T14, T15**: close the loop from escapes and the owner's device results back into autopilot.
4. The rest as P3.
