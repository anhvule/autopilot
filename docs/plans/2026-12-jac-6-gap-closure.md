# Plan: closing the gaps from the JAC-6 live run

Source: grilling session (2026-12-05) against [the JAC-6 run gaps](../2026-12-05-jac-6-run-gaps.md) (G1–G21) and [the testing gaps](../2026-12-05-testing-gaps.md) (T1–T17). Every gap was checked against `main` @ `b52207d`. Vocabulary: [CONTEXT.md](../../CONTEXT.md). This plan comes out of the harness-completion plan's [M2 live run](2026-12-harness-completion.md). It holds M2's findings, so harness-completion does not grow by 19 rows (Q9).

House rules stay: a rule that matters is a checker that exits non-zero, and every ticket ends with `python3 selftest.py` passing. Architecture stays [ADR 0001](../adr/0001-shared-core-plus-generated-stack-adapter.md) through [ADR 0005](../adr/0005-proofs-bound-to-build-fingerprint.md). No new ADR. Ticket 01 extends ADR 0004's launcher to the entry scripts and adds a note to that ADR.

Tickets live in [`.scratch/jac-6-gap-closure/issues/`](../../.scratch/jac-6-gap-closure/issues/). Each is one run and one PR. There is no separate spec (Q22): the two gap docs are the problem statement, and this file holds the testing decisions.

## Where main stands

The check at `b52207d` found only G2 closed: the hook launcher fails closed. G7, G12, G16, T7 and T13 are partly closed. G5 is partly closed too, because a zero or unknown count already fails, but the Xcode 27 format is still not counted. Every other gap is open. Three findings changed the plan:

- **G3 is open on main.** `hooks/launch.py` covers only the hooks. `harness.py`, `hub.py`, `autopilot.py` and `tower.py` import `tomllib` at the top, and the skills call them with plain `python3`.
- **T7 has a cause.** `bootstrap.py:431` skips doctor's round trip whenever the test command contains `{sim}`. iOS test commands always do, so iOS is never round-tripped.
- **G12 is only half there.** The cold reader and the MISSING-means-a-ticket rule exist, but only inside the hub's spec flow (`spec.py:203-208`). `trigger.py:53-55` accepts the ready marker with no reality check.

## Settled decisions

| # | Decision |
|---|---|
| Q1 | Scope: P1 and P2 gaps from both docs. P3 is parked, apart from the ride-alongs in Q20 |
| Q2 | One ticket per real fix, numbered for this plan, each naming the G/T ids it closes. A coverage table maps every id |
| Q3 | Shape: this plan plus numbered tickets under `.scratch/jac-6-gap-closure/`, landed by the `plan/jac-6-gap-closure` branch's own PR |
| Q4 | Plan against `origin/main`; the stale feature checkout is not a base |
| Q5 | Spendly-side fixes (G20, G21) are owner actions, not tickets |
| Q6 | G1: `doctor` and the guard (once per session) warn when the plugin root is not on `main` or is behind its remote. This is a warning, never a FAIL. A documented install path keeps the plugin out of the dev checkout. A selftest requires a `plugin.json` version bump when `skills/`, `hooks/` or `agents/` change |
| Q7 | The Xcode 27 fixture is Spendly's JAC-6 `check-test.log`, scrubbed of user names, paths and simulator UDIDs |
| Q8 | Each ticket needs a checker and a selftest. Doc-only is allowed only where no checker can judge the behaviour (T4, T5, G16). T1 gets a replay fixture |
| Q9 | A new plan, linked from harness-completion's M2 row. Harness-completion's stop condition is amended to point M2's findings here |
| Q10 | JAC-6 is recorded on harness-completion ticket 13 as the iOS half of M2 (see Manual steps for what stays open) |
| Q11 | G3: the interpreter finder moves out of `hooks/launch.py` into one shared module. Each entry script re-execs under 3.11+ before importing `tomllib`. SKILL.md keeps plain `python3`. The local `pyver` patch is discarded; its test cases may be borrowed |
| Q12 | G12: a deterministic checker on the ticket contract's `## Repo reality` table. Each `file:line` row must exist at base. Each MISSING row must name a prerequisite ticket. Enforced in `trigger.py` (Autopilot refuses the ticket) and `harness init` (attended runs stop). The table is written by the existing cold reader through a new `hub reality` command |
| Q13 | T7: every doctor run checks `tests_ran_regex` against the bundled Xcode 27 fixture. `doctor --full` resolves `{sim}` and runs the real round trip, printing the count; `harness-init` runs it once. A count of 0 or no match is a FAIL |
| Q14 | G8: `autopilot ticket <ID> --contract <file>` reads one Linear ticket. The harness stays independent of any tracker |
| Q15 | T2: `done` prints a draft review check and writes `reports/rc-draft.md`. Only `harness rc accept <T>` appends it to `.harness/review-checks.md` |
| Q16 | T10: a test that fails and then passes on retry is recorded as flaky and listed. It blocks `done` only when this run added or changed the test |
| Q17 | G17: a second session on a live run is refused, with `--take-over` to hand it over. The lock records holder pid, start time and a heartbeat. A heartbeat older than 30 minutes is stale, and takeover is automatic and journaled |
| Q18 | G18/T15: `harness owner <T> device-result <item> pass\|fail` updates the PR body through `harness pr`'s path. A `fail` also records a change-request |
| Q19 | `done` refuses a `device` item that is not verified and has no passing `e2e` companion proof, unless the plan review recorded that no simulator test can drive it |
| Q20 | P3 ride-alongs: G9 joins G8, G15 joins G4, T5 joins T4, T13 joins T12. Other P3s stay parked |
| Q21 | Ticket list and order as below |
| Q22 | No spec file; the gap docs are the source |
| Q23 | Written in a fresh worktree from `origin/main`. The owner's dev checkout is left untouched; its cleanup is under Manual steps |

## Tickets

| # | Ticket | Gaps | P | Blocked by |
|---|---|---|---|---|
| 01 | [Entry scripts re-exec under Python 3.11+](../../.scratch/jac-6-gap-closure/issues/01-entry-scripts-python-launcher.md) | G3 | P2 | — |
| 02 | [Stale plugin warning, install path, version bump](../../.scratch/jac-6-gap-closure/issues/02-plugin-freshness.md) | G1 | P1 | — |
| 03 | [Xcode 27 fixture and test-count regex](../../.scratch/jac-6-gap-closure/issues/03-xcode27-test-count.md) | G5, T6 | P1 | — |
| 04 | [iOS doctor: fixture check and `doctor --full`](../../.scratch/jac-6-gap-closure/issues/04-ios-doctor-round-trip.md) | T7 | P2 | 03 |
| 05 | [Wrong saved or shown data is at least P2](../../.scratch/jac-6-gap-closure/issues/05-severity-wrong-data.md) | T1 | P1 | — |
| 06 | [Device items get a simulator companion](../../.scratch/jac-6-gap-closure/issues/06-device-companion-proof.md) | T3, G19, T4, T5 | P1 | — |
| 07 | [Repo-reality gate before the ready marker](../../.scratch/jac-6-gap-closure/issues/07-repo-reality-gate.md) | G12 | P1 | — |
| 08 | [Repeated `--set` adds up; `--touches` takes both forms](../../.scratch/jac-6-gap-closure/issues/08-cli-repeated-flags.md) | G4, G15 | P2 | — |
| 09 | [`autopilot ticket` writes the contract; init copies it](../../.scratch/jac-6-gap-closure/issues/09-ticket-intake.md) | G8, G9, G10 | P2 | — |
| 10 | [`harness clarify answer`](../../.scratch/jac-6-gap-closure/issues/10-clarify-answer.md) | G14 | P2 | — |
| 11 | [Run lock with an owner and `--take-over`](../../.scratch/jac-6-gap-closure/issues/11-run-lock-ownership.md) | G17 | P2 | — |
| 12 | [`harness pr` resolves `--body-file`](../../.scratch/jac-6-gap-closure/issues/12-pr-body-file-path.md) | T16 | P2 | — |
| 13 | [Owner device result updates the PR](../../.scratch/jac-6-gap-closure/issues/13-owner-device-result.md) | G18, T15 | P2 | 06, 12 |
| 14 | [`prove`: one command per item; static proofs cite lines](../../.scratch/jac-6-gap-closure/issues/14-prove-distinct-cmd-static-lines.md) | T12, T13 | P2 | — |
| 15 | [Flaky tests are recorded, not absorbed](../../.scratch/jac-6-gap-closure/issues/15-flaky-test-record.md) | T10 | P2 | — |
| 16 | [Checks see parallel clones; new UI tests run in the full suite](../../.scratch/jac-6-gap-closure/issues/16-parallel-clone-checks.md) | T9 | P2 | 03 |
| 17 | [Escapes draft a review check](../../.scratch/jac-6-gap-closure/issues/17-escape-drafts-review-check.md) | T2 | P2 | 13 |
| 18 | [Migration lane needs an automated upgrade proof](../../.scratch/jac-6-gap-closure/issues/18-migration-upgrade-proof.md) | T14 | P2 | 06 |
| 19 | [Docs: reviewers without the plugin; early simulator notice](../../.scratch/jac-6-gap-closure/issues/19-docs-reviewers-sim-notice.md) | G16, G7 | P2 | — |

The P1 tickets 01–07 go first. Ticket 07 is the only one sized M, so it starts last among them. Ticket 01 is P2 but goes first, because until it lands every harness command fails on a Mac whose `python3` is 3.9. After that, these chains can run in parallel: 03 → {04, 16}; 06 → 18; {06, 12} → 13 → 17; 02; 05; 07; 08; 09; 10; 11; 14; 15; 19.

Shared files decide the rest of the order, the rule gap-closure used. Tickets 06, 13 and 18 all edit the `done` gate in `harness.py`, so they wait for each other. Tickets 14 and 15 also edit `harness.py`, but separate commands, so they may run alongside.

Landing the planning docs is the `plan/jac-6-gap-closure` branch's own PR, not a ticket. That PR carries: both gap docs, this plan, the tickets, the harness-completion edits, M2's `live-run-findings.md` and the new glossary terms.

## Coverage

Every gap in both docs, and where it went.

| Gap | Where | Gap | Where |
|---|---|---|---|
| G1 | 02 | T1 | 05 |
| G2 | Closed on main (ADR 0004) | T2 | 17 |
| G3 | 01 | T3 | 06 |
| G4 | 08 | T4 | 06 |
| G5 | 03 | T5 | 06 (ride-along) |
| G6 | Parked | T6 | 03 |
| G7 | 19 (doctor already prints the command) | T7 | 04 |
| G8 | 09 | T8 | Parked |
| G9 | 09 (ride-along) | T9 | 16 |
| G10 | 09 | T10 | 15 |
| G11 | Parked | T11 | Parked |
| G12 | 07 | T12 | 14 |
| G13 | Parked | T13 | 14 (ride-along) |
| G14 | 10 | T14 | 18 |
| G15 | 08 (ride-along) | T15 | 13 |
| G16 | 19 (head check already on main) | T16 | 12 |
| G17 | 11 | T17 | Parked |
| G18 | 13 | | |
| G19 | 06 | | |
| G20 | Owner action | | |
| G21 | Owner action; the `harness-init` report line is parked | | |

## Parked

These are P3 and not scheduled. Each one is a candidate row for the next grilling, and only if a run hits it again.

- G6: `harness-init` offers to create a private GitHub repo when there is no remote.
- G11: `autopilot check` looks for the Linear key and prints the one Keychain command.
- G13: a scope note when a blocking answer widens the run, plus a scorecard count.
- G21: `harness-init` lists uncommitted setup files in its report.
- T8: warn about empty or template-named placeholder tests.
- T11: `checks` reports the slowest tests; the handoff names template tests over 30 s.
- T17: recorded real Linear responses as fixtures; `autopilot check --live`.

## Testing decisions

- Assert outside behaviour only: exit codes, printed PASS/FAIL or READY lines, and files on disk (proof rows, journal lines, `rc-draft.md`, the lock file). Do not assert private helper names.
- The seam is the CLI under selftests, the same pattern as `tests/test_harness.py`, `tests/test_ios.py`, `tests/test_bootstrap.py`, `tests/test_learn.py`, `tests/test_trigger.py` and `tests/test_hub.py`.
- Prefer fakes to live stacks: `tests/fake_*.py` for drivers, `gh` and Linear, and captured output in `tests/fixtures/`. Neither Xcode nor live Linear may be needed for the suite to pass.
- Captured fixtures (Xcode 27 output, the JAC-6 review record) are scrubbed before they are committed: no user name, home path, simulator UDID or token.
- A behaviour that only a model can show, such as a reviewer grading a finding, is tested through what it leaves on disk. Examples: a replayed review record that the checker grades, and a plan-review record the `done` gate reads.
- Every ticket ends with `python3 selftest.py` passing on macOS with Python 3.12, and with `/usr/bin/python3` (3.9) for ticket 01.

## New glossary terms

Added to CONTEXT.md by this plan's PR: **repo reality**, **companion proof**, **flaky test**, **device result**.

## Owner actions (Spendly)

- [ ] G20: pick one harness. If it's autopilot, remove or archive the older `/task` harness (`scripts/harness/`, `.claude/skills/task-*`, `.claude/.gate-passed`).
- [ ] G21: commit `.harness/` and `.claude/settings.json` (solo policy).
- [ ] After ticket 13 lands, record A4's real-phone result on JAC-6 with `harness owner JAC-6 device-result A4 …`.

## Manual steps

- In the dev checkout (`/Users/jackle/Documents/autopilot`, branch `ticket/04-api-localhost-prove-redacted-auth`), discard the local `pyver` patch. Ticket 01 replaces it.
  ```bash
  git -C /Users/jackle/Documents/autopilot restore autopilot/autopilot.py skills/build/scripts/harness.py skills/hub/scripts/hub.py tower/tower.py
  ```
  ```bash
  rm /Users/jackle/Documents/autopilot/skills/build/scripts/pyver.py /Users/jackle/Documents/autopilot/tests/test_pyver.py
  ```
- In the same checkout, delete the stale untracked deferred-capabilities files. Main already holds the real 01–19, and harness-completion's Manual steps asked for this.
  ```bash
  rm /Users/jackle/Documents/autopilot/.scratch/deferred-capabilities/spec.md /Users/jackle/Documents/autopilot/.scratch/deferred-capabilities/issues/0{1,3,5,6,7,8}-*.md
  ```
- Then switch the dev checkout to `main` and pull, so the plugin stops loading from a stale branch (G1). Do this before ticket 02 lands, which only warns.
- Harness-completion ticket 13 still owes its API half: an API repo, Autopilot picking tickets up from Linear, and Tower in shadow mode. JAC-6 was an attended iOS run.

## Stop condition

The plan is complete when tickets 01–19 are merged, or the owner drops one in writing. Then a second live iOS run checks that JAC-6's escapes are now caught:

- a replay of the amount-hint finding is graded P2 or higher;
- the add, edit and delete flow behind the total is proven by an XCUITest companion;
- the test count is not zero and matches the log.

New gaps from that run go here as rows if they fit a ticket. Otherwise they need a new grilling.
