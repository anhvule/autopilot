# Roadmap: review integrity and landing after draft

Source: grilling (2026-12-14) that compared the harness with two public agent-engineering walkthroughs (a Claude Code security-minded review loop, and John's multi-reviewer / gated-landing loop). Checked against current `main`. Vocabulary: [CONTEXT.md](../../CONTEXT.md). Sibling: [2026-12-pr-lifecycle-roadmap.md](2026-12-pr-lifecycle-roadmap.md) (stale base, docs, PR watch design, run caps).

This is a **roadmap**: ordered capabilities, exit criteria, and non-goals. Tickets live under [`.scratch/review-and-landing/`](../../.scratch/review-and-landing/).

House rules stay: a rule that matters is a checker that exits non-zero; every change ends with `python3 selftest.py` passing. Architecture stays [ADR 0001](../adr/0001-shared-core-plus-generated-stack-adapter.md) and [ADR 0002](../adr/0002-goal-first-runs-over-staged-pipeline.md). Draft-only stays until a later ADR lifts it for chains only ([harness-completion M9](2026-12-harness-completion.md)).

## What the harness already does

Proof that must pass, a fresh-eyes reviewer that sees only the diff, and a Review depth set by risk (skim / read the risky files / read the diff). Full lane also runs a checklist code reviewer. Escapes become review-check drafts about every five runs. Delivery stops at a draft PR.

## What the videos add (gaps)

| Area | Gap |
|---|---|
| During review | A security pass that can block; several hunters then a vote; a hard round cap; past incidents as the reviewer's daily test; a per-area `REVIEW.md` brief |
| After draft | How to undo / feature flag / canary; watch until CI is green and the base merges cleanly; low-risk auto-merge with a human-only classifier |
| John's extras | Confidence table; summary shorter than the diff; large diffs split; an hourly goal that applies review comments |

## Settled decisions

| # | Decision |
|---|---|
| Q1 | Scope: capabilities A–N below. Voting hunters (H), incident replay (I), merge-tier / auto-merge (K), and apply-comments watch (N) need their own grilling before tickets; this roadmap only names them. |
| Q2 | Draft-only stays. Nothing in this roadmap marks a PR ready or merges it. Merge-ready / launch-ready and auto-merge wait on the M9 ADR. |
| Q3 | PR watch notify (capability E) is built **now**. The earlier "waiting-on-trigger" for [pr-lifecycle E](2026-12-pr-lifecycle-roadmap.md) is lifted for the notify step only; the bounded `--ci` turn stays on its own trigger until a second grilling says otherwise. |
| Q4 | A review **round** is one distinct HEAD that has at least one `code` or `fresh` review. Cap is **3**. Recording a fourth fails; `done` fails. The run parks with `harness wait <T> owner "review round cap: ask for a different approach"`. Re-reviews after a fix cover only the delta from the previous review HEAD. |
| Q5 | Finding **class** is required on every `code` / `fresh` / `security` finding: `important`, `nit`, or `pre-existing`. Style, diagnostics, and cleanup are not filed. Every finding is fixed or rejected with a note before `done`. Open P1/P2 still block; a `pre-existing` finding is closed with `--how rejected --note "pre-existing: …"`. |
| Q6 | Security review is its own `kind: security`. Required on the full lane, and on the quick lane when `Risk areas:` includes `security`. Open P1/P2 from it block `done` the same way as code/fresh. |
| Q7 | `## Revert` is required on every PR body: at least one concrete how-to-undo line (revert the commit, turn a named flag off, or roll back a named release). A default-off flag is still checked by Hub `spec-check` for `Merge: auto` tickets; the build harness does not invent flags. |
| Q8 | Order A → B → C → D → E in one track. F and L next. H, I, J, K, M, N stay named until grilled. |
| Q9 | New terms below land in CONTEXT.md with the PR that builds each capability. |
| Q10 | Evidence bar: selftests prove each Done-when line; plugin version bumps once per landed PR. |

## New terms

**Review round**: one distinct commit SHA that received a `code` or `fresh` review in the run. Parallel reviewers at the same HEAD are one round.

**Round cap**: the hard limit of three Review rounds. Hitting it stops further code/fresh recording and blocks `done` until the owner redirects the approach.

**Rounds-to-pass**: the number of Review rounds on the Scorecard when `done` first exits 0.

**Finding class**: `important`, `nit`, or `pre-existing` on a review finding. Not the same as severity (P1/P2/P3).

**Security review**: a cold review whose only job is security-relevant defects; recorded as `kind: security`.

**Revert section**: the PR body's `## Revert` lines that say how to undo the change.

**PR watch**: Autopilot's watch over a delivered draft for red CI and merge conflicts (notify step in this roadmap).

## Order of work

### A. Review round cap

**Done when** selftests prove:

1. Distinct HEADs with a `code` or `fresh` review count as rounds; two kinds at the same HEAD count as one.
2. Recording a `code` or `fresh` review for a fourth distinct HEAD fails with `review round cap`.
3. `review` status / `done` fail while four or more rounds exist, or while three rounds exist and a P1/P2 from those reviews is still open after the third.
4. After the third round with open P1/P2, the skill tells the run to `harness wait <T> owner "review round cap: ask for a different approach"`.
5. Scorecard carries `rounds_to_pass` (distinct heads) and keeps `review_rounds` (raw code+fresh count).
6. Build skill: after round 1, reviewers get the delta from the previous review HEAD only.

**Out of this slice:** raising the cap per ticket; killing the terminal; voting.

### B. Revert section

**Done when** selftests prove:

1. `pr_body_problems` refuses a body without `## Revert`.
2. `## Revert` must contain at least one non-empty line that is not only a heading.
3. `pr` and `done` re-read the live PR body the same way they re-read `## Risk`.
4. `run-files.md` documents the section.
5. Test helper auto-fills a safe default Revert line when a test is not about this gate (same pattern as Risk).

**Out of this slice:** requiring a feature flag by name; canary watchers; merge-ready labels.

### C. Finding classes

**Done when** selftests prove:

1. `review record` refuses a `code` / `fresh` / `security` finding that lacks exactly one of the tags `important`, `nit`, `pre-existing`.
2. Reviewer agent prompts say: do not file style, diagnostics, or cleanup; tag every finding with a class; demand file + line.
3. `done` / `review` status fail on any open finding (including P3).
4. Rejecting a `pre-existing` finding still needs `--note` starting with `pre-existing:`.

**Out of this slice:** a second voting group; dropping P3 from the schema.

### D. Security review

**Done when** selftests prove:

1. `kind: security` is accepted by `review record`.
2. Full lane requires a security review that covers HEAD.
3. Quick lane with `security` in `Risk areas:` requires it; other quick runs do not.
4. Open P1/P2 from a security review block `done`.
5. Agent `agents/security-reviewer.md` exists and is dispatched from the build skill with the same cold-start rules as the other reviewers.
6. Privacy and analytics lenses stay deferred (harness-completion M4).

**Out of this slice:** OWASP checklist expansion; lens disposition tables.

### E. PR watch notify

**Done when** selftests prove the [pr-lifecycle E step 1](2026-12-pr-lifecycle-roadmap.md) Done-when lines, and ticket [08](../../.scratch/pr-lifecycle/issues/08-pr-watch-notify.md) moves to ready/done. Trigger for notify is considered fired by this grilling.

**Out of this slice:** `--ci` bounded fix turns (still waiting on their trigger).

### F. Area REVIEW.md briefs (next)

Owners may add `.harness/REVIEW.md` and/or `.harness/review/<area>.md`. Reviewers are handed matching briefs at dispatch. Schema: failure modes, paths to skip, demand for file+line, summary that starts with a count. Learned `review-checks.md` stays the after-the-fact path.

### L. Confidence in handoff (next)

Handoff gains a short confidence table (area → low/med/high). A low cell is listed under Needs you as `[risk]`.

### Named, not ticketed yet

| Id | Topic | Why parked |
|---|---|---|
| G | Bounded `--ci` fix turn | pr-lifecycle E2 trigger unchanged |
| H | Parallel hunters + vote | Needs a grilling on vote threshold and noise |
| I | Incident replay as reviewer daily test | Needs production incident corpus |
| J | Feature flag / canary / merge-ready vs launch-ready | Needs M9 ADR for anything past draft |
| K | Diff classifier → human-or-auto merge tier | Same ADR; agent approval never counts as human |
| M | Summary shorter than diff; large diff split | Product rule, not a checker yet |
| N | Hourly apply-comments goal | New Autopilot loop; separate design |

## Relationship to other docs

| Doc | Role |
|---|---|
| [2026-12-pr-lifecycle-roadmap.md](2026-12-pr-lifecycle-roadmap.md) | A–D there stay as written. This roadmap owns review-loop integrity and lifts E notify. |
| [2026-12-harness-completion.md](2026-12-harness-completion.md) | M4 lenses and M9 auto-merge stay the late homes for privacy/analytics and merge-tier. |
| [agent-harness-blueprint.md](../../agent-harness-blueprint.md) §4.6 / §7.6 | Lenses and chains remain the long-form design; this roadmap does not replace them. |

## Stop condition

Capabilities A–E merged with CONTEXT terms and a green `python3 selftest.py`. F and L have tickets ready. H–K, M, N remain named until grilled.
