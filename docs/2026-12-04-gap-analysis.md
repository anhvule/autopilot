# Gap document: harness vs. the three source documents

Date: 2026-12-04 · Checked at: `main` @ `41cec9a` · Supersedes `2026-12-gap-analysis.md` (checked at `343ae50`)

Sources:

- **BP**: `agent-harness-blueprint.md`
- **API**: `api-harness-deep-dive.md`
- **iOS**: `ios-harness-deep-dive.md`

`§` numbers refer to those documents. File paths refer to the commit above.

## 1. Verdict

The three documents are **not fully implemented**.

- **Built:** the core loop (one ticket, one worktree, scripted proof, cold review, draft PR, handoff).
- **Built in simpler form:** the hub, the API adapter, the iOS adapter, Autopilot, retro.
- **Absent:** several whole subsystems, most of them parked on purpose (§5).
- **Broken:** one test fails (G1).

## 2. How this was checked

- Ran `python3 selftest.py` on `main` with Python 3.12.16: **386 tests, 385 passed, 1 failed**.
- Reproduced: the guard under system Python 3.9.6 blocks a `.env` read (exit 2). The contract diff reports a removed field and a changed type as breaking.
- Everything else rests on reading and searching the code.
- **Not done:** no live ticket run, simulator, Linear pickup, Telegram or Slack. "Built" means the code is there, not that it works against live services.
- Script-level detail in the deep dives is grouped, not checked line by line.

## 3. Closed since the previous analysis

| Previous finding | Closed by |
|---|---|
| D1: guard hook silently off on Python 3.9 | `hooks/launch.py` (gap-closure 02) |
| D2: contract diff missed schema changes and did not gate `done` | gap-closure 03, 04 |
| D3: stopping a dead API server crashed on macOS | gap-closure 01 |
| Proofs tied to HEAD | Build fingerprint (gap-closure 05) |
| iOS unknown test count could pass | gap-closure 06 |
| Tx arming lifted the guard for 15 minutes; shell taps allowed | One-shot arming, shell taps refused (gap-closure 07) |
| I6 and I7 not stated or enforced | Test-count gate and build-skill limits (gap-closure 08) |
| No break-it pass | Basic pass with dispositions (gap-closure 09) |

The capabilities in the [roadmap](plans/2026-12-deferred-capabilities-roadmap.md) (0–3) are built. The one open done bar is a green suite (G1).

## 4. Open gaps

**Priority:** **P1** broken today · **P2** weakens safety or unattended operation · **P3** parity with the source documents.
**Size** is an estimate: S (under a day), M (a few days), L (a week or more).

### 4.1 Defect

| ID | Gap | Evidence | Done when | P | Size |
|---|---|---|---|---|---|
| G1 | `hub new <slug> --kind answer --ask-file f "extra words"` succeeds and silently drops the extra words. On Python 3.12.16 the parser puts them in `ask`, so the rejection in `main()` never runs | `tests/test_hub.py` `test_slug_rules` fails; `skills/hub/scripts/hub.py` `cmd_new` | `cmd_new` refuses `--ask-file` together with trailing words, and the suite passes | P1 | S |

### 4.2 Safety

| ID | Gap | Source | P | Size |
|---|---|---|---|---|
| S1 | Settings deny rules cover only `Read`. `Edit`, `Grep` and shell reads of secret files rely on the guard hook alone | API §1, §3 | P2 | S |
| S2 | PR media accepts any image or video; nothing refuses secret screens (seed, keys) before pushing them | iOS §7.10 | P2 | S |
| S3 | Seed phrases and OTPs have no type-by-script path, so a run that needs sign-in has no safe way to do it | iOS §7.6 | P2 | M |
| S4 | The tap guard does not model covering elements, and `eval` or a command built in a variable can hide a shell tap (stated in `references/ios.md`) | iOS §7.6 | P2 | M |
| S5 | Retry caps (two per failure class) are not enforced in code | API §7 I9 | P3 | S |
| S6 | Backups go to `~/.harness/backups`, not a committed hub folder with a remote, so a lost disk loses a team repo's harness | BP §8.3 | P2 | S |

### 4.3 Unattended operation (Autopilot)

| ID | Gap | Source | P | Size |
|---|---|---|---|---|
| A1 | No coordinator: a waiting run only sends a macOS notification. Nothing wakes the hub to answer or resumes the run | BP §7.5 | P2 | L |
| A2 | No `agent: retry`. A ticket already in the ledger is skipped until the owner runs `reset` | BP §7.1 | P2 | S |
| A3 | A blocker clears only when its state type is `completed`; no configurable unblock states | BP §7.2 | P3 | S |
| A4 | No recovery from an API error on screen, a logged-out agent, or an update prompt | BP §7.4 | P2 | M |
| A5 | Cleanup starts only on a merged PR, not on a completed ticket. A PR closed unmerged has no status | BP §7.4 | P3 | S |
| A6 | The dispatch kickoff sends no session-title clause (`hub kickoffs` does) | BP §5.1, §7.4 | P3 | S |
| A7 | The hub has no "mark agent ready" step that runs `spec-check` before writing the marker | BP §7.1 | P3 | M |

### 4.4 Core run

| ID | Gap | Source | P | Size |
|---|---|---|---|---|
| C1 | Lanes are `quick` and `full` only: no `standard` lane or "meaningful change" review rule | API §4.1 | P3 | M |
| C2 | Missing entry flags: `--quick`, `--full`, `--base`, `--no-worktree`, `--auto-plan`, `--auto-push`, `--one-step` | API §4, iOS §4 | P3 | M |
| C3 | Fix mode has no rebase mode (`range-diff`) and no scope gate for unrelated problems | API §5.4 | P3 | M |
| C4 | Nothing requires a new regression test to be shown failing without the fix | API §8.1 | P3 | S |
| C5 | `harness pr` sets no self-assignee, checks no title length and no migration-number collision | API §10, iOS §9 | P3 | S |
| C6 | Verify index is a plain table: no Asked/Now columns, "How to try it", history, HTML page, `--plan-check`, `--affected` or demo review | API §8.6, iOS §7.2 | P3 | M |
| C7 | No limit of 2–6 acceptance items and no recorded owner waivers | iOS §11 | P3 | S |
| C8 | No run-status command or statusline; `autopilot status` covers Autopilot tickets only | API §3–4, iOS §4 | P3 | S |
| C9 | No skill amendments mechanism | API §9.4, iOS §8.2 | P3 | S |
| C10 | Check ladder: no tiers, known-red signature age or path rules, or Docker serialization | BP §6.4 | P3 | M |

### 4.5 API adapter

| ID | Gap | Source | P | Size |
|---|---|---|---|---|
| P1 | No promotion of `wip/` e2e specs | API §8.3 | P3 | S |
| P2 | Probe response schemas are passed by hand and support a subset of JSON Schema | API §8.4 | P3 | M |
| P3 | Contract diff is JSON only, follows same-document `$ref` only, and never boots the base branch to dump its spec (`--generated` reads a committed file). No `oasdiff` was decided in gap-closure Q5 | API §8.5 | P3 | M |

### 4.6 iOS adapter

| ID | Gap | Source | P | Size |
|---|---|---|---|---|
| I1 | Simulator selection takes the **newest** runtime (`pick_device`); the document says never to auto-pick it. No pin file | iOS §7.4 | P2 | S |
| I2 | No device prep, per-device locks, UI leases or sign-in marker | iOS §7.4 | P3 | M |
| I3 | The fingerprint keeps proofs valid, but there is no build wrapper that reuses a recorded PASS, no install marker, second build backend or first-failure excerpt | iOS §7.5 | P3 | M |
| I4 | Mock backend is fixed routes plus a request log: no schema validation, sequences, scenario inheritance, handlers, proxy or record | iOS §7.8 | P3 | L |
| I5 | Design review has no delta-spec Figma investigator | iOS §7.9 | P3 | M |
| I6 | No lint-on-edit, turn-end lint or context-size hooks | iOS §3 | P3 | M |
| I7 | Per-area proofs for deep contracts are not required: a `risk` tag only forbids `static` | iOS §7.1, §11.1 | P2 | M |
| I8 | No demo reviewer, build verifier or perf analyst agents; no OTA, perf, status or worktree skills | iOS §4, §6 | P3 | L |
| I9 | Review has no noise rules or per-mode checklist triggers | iOS §8 | P3 | S |
| I10 | No Apple Xcode agent skills | iOS §11 | P3 | S |

### 4.7 Hub

| ID | Gap | Source | P | Size |
|---|---|---|---|---|
| H1 | Task kinds are `answer`, `investigate`, `spec`: no `design` or `change`, so no hub-made worktrees | BP §4.3 | P3 | M |
| H2 | Break-it is basic: no claim tables, document snapshot or reopen on edit, review kit or `review-gap` events. A task with no record passes `spec-check` (kept optional by roadmap capability 3) | BP §4.5 | P2 | M |

### 4.8 Learning and metrics

| ID | Gap | Source | P | Size |
|---|---|---|---|---|
| L1 | Token totals only: no pricing table, cost estimate, per-agent attribution or timing by phase | BP §6.1, API §11, iOS §10 | P3 | M |
| L2 | Scorecard and diagnostic budgets are much smaller than described | iOS §10 | P3 | M |
| L3 | No weekly release cap. Reverting an expired watch is an instruction in the retro skill, not a script | BP §9.1 | P3 | S |
| L4 | The replay gate trusts the recorded `fired_on_escape` and `misfires` values | BP §9.1 | P2 | M |
| L5 | Scoreboard is per repo: no cross-harness view or dashboard | BP §9.4 | P3 | M |

## 5. Parked on purpose

Missing, and a repo document says so.

| Item | Source | Parked by |
|---|---|---|
| Auto-merge chains and chain report | BP §7.6 | README, roadmap non-goals |
| Security, privacy and analytics lenses | BP §4.6 | README, gap-closure watch list |
| Second brain, intake, golden-set eval | BP §9.3 | README, roadmap non-goals |
| Codex adapters, per-run host choice, `handover` | BP §2, §7.7 | README, roadmap non-goals |
| Hub retro and lessons table | BP §9.2 | README, roadmap non-goals |
| Simulator slot pool | iOS §7.3 | README, roadmap non-goals |

A1, A2 and A3 are also on the gap-closure watch list.

## 6. Replaced by design

Not counted as gaps.

| Source design | Replaced by |
|---|---|
| Staged router, planner, worker, verify and ship units; envelopes; router and agent guards (API §5–6, iOS §4–5) | [ADR 0002](adr/0002-goal-first-runs-over-staged-pipeline.md): one goal-first run with a done checker |
| Hand-built harness per repo (BP §6) | [ADR 0001](adr/0001-shared-core-plus-generated-stack-adapter.md): shared core plus stack adapter |
| Herdr terminal multiplexer (BP §2, §7) | tmux |

## 7. Housekeeping

- Gap-closure tickets 03, 04 and 07 still read `ready-for-agent` with unchecked boxes, although their PRs merged.
- Tickets 01, 02, 05, 06 and 08 read `ready-for-review` with the suite box unchecked.
- The README's `--plugin-dir` example uses `/Users/jale/...`.

## 8. Suggested order

| # | Work | Why |
|---|---|---|
| 1 | G1, then the §7 ticket statuses | Restores a green suite, the repo's done bar |
| 2 | S1, S2, I1, S6 | Small, and each protects secrets or proof reliability |
| 3 | A2, A4, then A1 | The biggest holes in unattended runs |
| 4 | S3, I7 | Needed before running value-moving apps for real |
| 5 | H2, L4 | Matter once contracts leave the hub or review checks pile up |

All P3 rows are parity work. The roadmap's rule is to build a deferred capability only when it unblocks a real run, and its stop condition says anything beyond capability 3 needs a new planning session first.
