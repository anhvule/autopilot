# Task 03 — PR-ready handoff verdict (research-pack gap review)

**Mode:** Already implemented (`1adcc21`). **Do not greenfield.** Review against the research pack and fix only what is missing or wrong.

**Source of truth (read in order):**
1. `.scratch/tower-m3-m4/research/overview.md`
2. `.scratch/tower-m3-m4/research/ticket-pointers.md` (section ## 03)
3. `.scratch/tower-m3-m4/research/seams.md` (section ## 03)
4. `.scratch/tower-m3-m4/research/files.md`
5. `.scratch/tower-m3-m4/research/tests.md`
6. Acceptance checklist: `.scratch/tower-m3-m4/issues/03-tower-pr-ready-handoff-verdict.md`

**Work location**
- Branch: `integrate/tower-m3-m4` at `/Users/jackle/Documents/autopilot` (implementation already on integrate via `1adcc21`)
- Ticket branch `ticket/03-tower-pr-ready-handoff-verdict` may record the gap-review package

## Acceptance (must hold)

- [ ] A delivered Ledger ticket produces a PR-ready notice with title, handoff verdict, and link
- [ ] Missing handoff fields degrade gracefully without inventing a verdict
- [ ] Selftest covers the enriched message shape on fakes
- [ ] `python3.12 selftest.py` passes (use 3.12; system python3 may lack tomllib)

## Research gaps to verify (ticket-pointers / seams §03)

- Message shape is no longer bare `PR ready · {detail}` — structured title / verdict / link
- Tower reads Autopilot `config.toml` for repo paths and opens `task/<T>/handoff.md`
- Verdict maps from handoff `## Needs you` (or empty when missing) — never invents content
- Selftest for enriched shape + graceful degrade (suggested cases in `tests.md`)

## Global constraints

- Ledger read-only — never write Autopilot ledger from Tower
- Prefer injectable fakes (no network / Keychain in selftest)
- Prefer Tower reading handoff over changing Autopilot delivered detail
- Fix only ticket-03 gaps; do not rework Slack ingest, free-text, Run, shadow, or draft Send flows

## Plan context (binding)

From `docs/plans/2026-11-autopilot-and-tower.md` / issue 03:
- When the Ledger hits delivered, the PR-ready phone message includes title, handoff verdict, and link — not bare status text.
