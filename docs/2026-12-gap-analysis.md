# Gap analysis: harness vs. the three source documents

Date: 2026-12-03 · Checked at: `main` @ `343ae50` (plugin version 0.7.0)

Sources:

- **BP**: [agent-harness-blueprint.md](../agent-harness-blueprint.md)
- **API**: [api-harness-deep-dive.md](../api-harness-deep-dive.md)
- **iOS**: [ios-harness-deep-dive.md](../ios-harness-deep-dive.md)

`§` numbers refer to sections in those documents. File paths and function names refer to the commit above, so pull `main` before following them.

## 1. Verdict

The three documents are **not fully implemented**. The core loop (one ticket, one worktree, scripted proof, cold review, draft PR, handoff) is built. The hub, the API adapter, the iOS adapter and the Autopilot are built in simpler forms. Several whole subsystems are absent, most of them deferred on purpose.

Status words used below:

| Status | Meaning |
|---|---|
| **Built** | Present and does what the document asks, possibly in a simpler shape |
| **Partial** | Present, with a named behavior missing |
| **Missing** | Not found in the repo |
| **Deferred** | Missing, and parked in the README or roadmap |
| **By design** | Replaced on purpose by an ADR; not counted as a gap |

## 2. How this was checked

- Read all three documents, the repo's docs, skills, agents and hooks, and the relevant parts of the scripts.
- Ran `python3 selftest.py` with Python 3.9.6 and 3.12.16.
- Reproduced defects D1, D2 and D3 directly.
- **Not done:** no live ticket run, simulator, Linear pickup, Telegram or Slack. "Built" therefore means the code is there, not that it was proven against live services.
- "Missing" rests on reading and searching the code. Fine-grained script behavior in the deep dives is grouped, not listed line by line.

## 3. Defects in what is already built

These matter more than the missing features, because the repo presents them as working.

### D1. The guard hook does not run under Python 3.9 (high)

- `hooks/hooks.json` runs `python3 -I hooks/guard.py`. In the shell checked, `python3` is `/usr/bin/python3` 3.9.6.
- `guard.py` imports `harness.py`, which imports `tomllib` (3.11+). The import fails before the guard's own error handling.
- **Reproduced:** feeding the guard a `Read` of `.env` exits 1 with `ModuleNotFoundError`. Under 3.12 it exits 2 and blocks.
- **Effect:** Claude Code blocks only on exit 2, so the secret, draft-only, main-tree and tap guards would all let calls through. This holds wherever hooks resolve `python3` to a version below 3.11.
- `harness doctor` checks for Python 3.11, but `harness.py` cannot start on 3.9 to report it.
- **Done when:** the guard either runs on 3.9 or exits 2 with a clear message, and a selftest covers it.

### D2. The API contract check cannot stop a run (high)

- `adapters/api.py` defines no `done_gates`, and `harness done` never calls or reads `contract-diff`. A run can be DONE with a breaking change, or without ever running the diff.
- `diff_openapi` compares only paths, methods and response status codes.
- **Reproduced:** removing a response field and changing another from string to integer gives `breaking: []`.
- The roadmap's done-when for the API adapter says the diff "fails the run on undeclared breaking changes", and the spec's user story 14 asks for `harness done` to stay non-zero. (BP §6.3, API §8.5)
- **Done when:** `done` requires a diff for the final HEAD, field removals and type changes count as breaking, and a declared break has an explicit way through.

### D3. Stopping a dead API server can crash on macOS (medium)

- `_kill_pid` in `adapters/api.py` handles only `ProcessLookupError`. On macOS, `killpg` on a group whose only member has exited but not been reaped raises `PermissionError`.
- **Reproduced:** both in isolation and as the repeatable failure of `test_already_running_unhealthy_restarts`.
- **Done when:** that case is treated as already stopped and the test passes on macOS.

### D4. Test suite is not green on this machine (medium)

| Python | Result |
|---|---|
| 3.9.6 (default) | `selftest.py` cannot start (`tomllib`) |
| 3.12.16 | 300 tests: 298 passed, 2 failed |

- One failure is D3.
- `test_legacy_ledger_row_gains_inspector_on_claim` failed once in the full run and passed on rerun. It hardcodes port 8800, which another app was listening on when checked. This is the likely cause, not a proven one.

## 4. Blueprint: hub, spec pipeline, Autopilot, learning

| Feature | § | Status | Gap |
|---|---|---|---|
| Repo registry, `additionalDirectories`, pull `--ff-only` | BP §3, §4.1 | Built | |
| Task folders, find/resume, journal, citation check | BP §4.2 | Built | |
| Task sizes | BP §4.3 | Partial | Only `answer`, `investigate`, `spec` (plus clarify). No `design` or `change`, so no hub-side worktrees |
| Spec pipeline, product question batch, cold read, `spec-check` | BP §4.4, §4.7 | Built | |
| Upstream probes, Figma shards and cataloger, sweeper | BP §4.4, §4.9 | Built | |
| Break-it review: claim tables, two critics, dispositions, review kit, `review-gap` events | BP §4.5 | Deferred | Roadmap capability 3 |
| Lenses (security, privacy, analytics) | BP §4.6 | Deferred | `spec-check` only requires a PRD `## Security` section and a Tracking table on screen tickets |
| Clarify file and cited answering | BP §5 | Built | |
| Shared run contract: run folder, worktree, tripwire, cold review, handoff check, waiting state, unattended | BP §6.1 | Built | |
| Token and cost accounting | BP §6.1 | Partial | Token totals only; no pricing table, cost or per-agent attribution |
| Lighter backend harness: check ladder T0–T5, known-red rules, Docker lock | BP §6.4 | Partial | Typecheck, lint, test, extra commands and known-red baseline. No tiers, signature age or path rules, or Docker serialization |
| Autopilot pickup: owner's edit, routing, blockers, caps, ledger, adopt | BP §7.1–7.3 | Built | |
| Pickup extras | BP §7.1–7.2 | Partial | No `agent: retry`; blockers clear only on `completed` (no unblock states); the hub has no "mark ready" step |
| Autopilot watching | BP §7.4 | Partial | No API-error resume, logged-out handling or update-prompt retry; cleanup only on a merged PR; kickoff sends no session-title clause |
| Coordinators: wake the hub for questions, resume the waiting run | BP §7.5 | Missing | A waiting run only notifies the owner |
| Auto-merge chains and chain report | BP §7.6 | Deferred | Contract fields are checked; no runtime. Hooks refuse merges |
| Codex or Claude per run, `handover` | BP §2, §7.7 | Deferred | `[ai.*]` config slot exists |
| Terminal backend | BP §7.8 | Built | tmux instead of Herdr |
| Safety contract | BP §8.1–8.2 | Partial | Mostly hooks and skill limits; see D1 |
| Harness backup | BP §8.3 | Partial | Manifest, secret tripwire, dry-run and typed confirm exist. Snapshots go to `~/.harness/backups`, not a committed hub folder with a remote |
| Scorecard, grade, retro, fix ladder, no net growth, check retirement | BP §9.1 | Partial | No weekly release cap or automatic revert of watched changes. The replay gate trusts the recorded `fired_on_escape` and `misfires` values |
| Hub retro and lessons table | BP §9.2 | Deferred | |
| Second brain, intake, golden-set eval | BP §9.3 | Deferred | |
| Cross-harness scoreboard and dashboard | BP §9.4 | Partial | Per-repo `scoreboard` only |

## 5. API deep dive

| Feature | § | Status | Gap |
|---|---|---|---|
| Secrets copied by script, never read | API §1, §3 | Partial | Settings deny only `Read`; `Edit`, `Grep` and shell reads rely on the hook (see D1) |
| Script set | API §2.1 | Partial | No run card (`state.py brief`), `spec-gate --before work`, statusline, or per-unit weight budget |
| Entry flags | API §4 | Partial | Has `--hub`, `--adhoc`, `--unattended`, `--fix`, `--contract`. No `--quick`, `--full`, `--base`, `--no-worktree`, `--auto-plan`, `--auto-push`, `--one-step` |
| Consequence-test lane | API §4.1 | Partial | `quick` and `full`; no `standard` lane or "meaningful change" review rule |
| Router, planner, worker, verify and ship units; context continuation | API §5, §6 | By design | [ADR 0002](adr/0002-goal-first-runs-over-staged-pipeline.md) |
| Fix mode | API §5.4 | Partial | `--fix` exists; no rebase mode (`range-diff`) or scope gate for unrelated problems |
| Run state and proof lineage | API §5.5 | Built | Proofs and reviews are tied to the build and HEAD |
| Spec binding and clarify parking | API §5.6 | Built | |
| Invariants I1–I14 | API §7 | Partial | I6 (never weaken tests) and I7 (never fabricate) are not stated in the build skill; I9 retry caps are not enforced in code |
| Unit checks, 0-tests failure | API §8.1 | Partial | No requirement to show a new regression test failing without the fix |
| Per-run server: port pairs, lock, migrations, health, session shutdown, gc | API §8.2 | Built | See D3 |
| E2E: coverage map, seed, vitest runner, flake marker | API §8.3 | Partial | No promotion of `wip/` specs |
| Live probe: redaction, response schema, negative calls | API §8.4 | Built | Schema support is a subset; schemas are passed by hand |
| Contract check | API §8.5 | Partial | See D2. Also no `oasdiff`; `--generated` reads a committed JSON spec instead of booting the base branch; no YAML |
| By-item verify page | API §8.6 | Partial | Simpler table; no Asked/Now, "How to try it" or history lines |
| Plan review and code review | API §9.1–9.2 | Built | Simpler checklist and report format |
| Learned checks and lesson floor | API §9.3 | Built | Starts empty, seeded from the owner's past bugs |
| Amendments | API §9.4 | Missing | |
| Ship and PR | API §10 | Partial | Draft PR, body sections and attribution check exist. No self-assignee or migration-number collision check |
| Scorecard and retro | API §11 | Partial | See BP §9.1; also no cost estimate or timing by phase |
| Machine setup and self-probe | API §12 | Built | `harness-init` and `doctor` |
| Status command and statusline | API §3, §4 | Missing | `autopilot status` covers only Autopilot tickets |
| Codex adapters | API §2, §12 | Deferred | |

## 6. iOS deep dive

| Feature | § | Status | Gap |
|---|---|---|---|
| Goal-first run with a scripted done checker | iOS §11 | Built | No owner waivers, 2–6 item limit, or Apple Xcode skills |
| Risk areas and what deep contracts owe | iOS §7.1, §11.1 | Partial | A `risk` tag forbids `static` proof; no per-area required proofs |
| Staged router, PLAN, BATCH, envelopes, router and agent guards | iOS §4–5 | By design | [ADR 0002](adr/0002-goal-first-runs-over-staged-pipeline.md) |
| Lint-on-edit, turn-end lint and context-size hooks | iOS §3 | Missing | |
| Verify index modes | iOS §7.2 | Partial | No HTML page, `--plan-check`, `--affected` or demo review |
| Simulator per run | iOS §7.4 | Partial | Picks the newest runtime, which the document says never to do. No device prep, locks, leases or sign-in marker |
| Warm slot pool | iOS §7.3 | Deferred | |
| Build fingerprint reuse, install marker, build backends, failure excerpts | iOS §7.5 | Deferred | Roadmap capability 2. Proofs are tied to HEAD |
| Zero tests is a failure | iOS §7.5 | Partial | Depends on `tests_ran_regex`; the roadmap asks for airtight selftests |
| UI driver | iOS §7.6 | Built | Pinned `mobilebuildmcp` |
| Secrets and OTP typed by script | iOS §7.6 | Missing | |
| Tap guard | iOS §7.6 | Partial | No block on raw shell taps (`simctl`, `axe`, `idb`, `cliclick`); no covering model; arming lasts 15 minutes and lifts the guard entirely, not for one tap; see D1 |
| Mock backend | iOS §7.8 | Partial | Fixed routes and a request log. No schema validation, sequences, scenario inheritance, handlers, proxy or record |
| Design review | iOS §7.9 | Partial | Reviewer and MATCH gate exist; no delta-spec investigator |
| PR media | iOS §7.10 | Built | Uses a media branch; no secret-screen refusal |
| Code and fresh-eyes review, lesson floor | iOS §8 | Partial | No noise rules or per-mode checklist triggers |
| Ship preflight | iOS §9 | Partial | No team PR checker integration beyond `[done] extra`, no title length rule |
| Scorecard and retro | iOS §10 | Partial | Much smaller field set; no cost or diagnostic budgets |
| Other agents: demo reviewer, build verifier, perf analyst, Figma investigator | iOS §6 | Missing | `ui-probe`, reviewers and lookup exist |
| OTA, perf, status and worktree skills | iOS §4 | Missing | |

## 7. Against the repo's own roadmap

[Roadmap](plans/2026-12-deferred-capabilities-roadmap.md):

| Capability | State |
|---|---|
| 0. Docs honesty | Done |
| 1. API stack adapter | Built, but done-when 4 (contract diff fails the run) is not met: D2 |
| 2. iOS adapter depth | Open |
| 3. Break-it | Open |

The roadmap, `.scratch/deferred-capabilities/spec.md` and several of its tickets (including 06 to 08) were untracked in the main checkout when this was written.

## 8. Suggested order

| # | Work | Why now | Size (estimate) |
|---|---|---|---|
| 1 | Fix D1 | Safety rules may be silently off | Small |
| 2 | Fix D3 and D4 | A green suite is the repo's done bar | Small |
| 3 | Fix D2 | Closes roadmap capability 1 | Medium |
| 4 | Roadmap capability 2: build fingerprint, zero-tests selftests | Already planned | Medium |
| 5 | Small safety gaps: raw shell taps, tap arming per item, I6 and I7 in the build skill | Cheap, protects value-moving apps and tests | Small |
| 6 | Coordinators and `agent: retry` | Biggest hole in unattended operation | Medium |
| 7 | Roadmap capability 3: break-it | Already planned | Medium |

Everything else marked Deferred or Missing is blueprint parity. The roadmap's own rule (Q1) is to build it only when it unblocks a real run.
