# Task 04 — New work: Slack Run → hub task; Linear notice only (research-pack gap review)

**Mode:** Already implemented (`258f3cf`). **Do not greenfield.** Review against the research pack and fix only what is missing or wrong.

**Source of truth (read in order):**
1. `.scratch/tower-m3-m4/research/overview.md`
2. `.scratch/tower-m3-m4/research/ticket-pointers.md` (section ## 04)
3. `.scratch/tower-m3-m4/research/seams.md` (section ## 04)
4. `.scratch/tower-m3-m4/research/files.md`
5. `.scratch/tower-m3-m4/research/tests.md`
6. Acceptance checklist: `.scratch/tower-m3-m4/issues/04-tower-new-work-slack-run-linear-notice.md`

**Work location**
- Branch: `integrate/tower-m3-m4` at `/Users/jackle/Documents/autopilot` (implementation already on integrate via `258f3cf`)
- Ticket branch `ticket/04-tower-new-work-slack-run-linear-notice` may record the gap-review package

## Acceptance (must hold)

- [ ] Slack “my work” events include a Run button
- [ ] Tapping Run starts a hub task (and does not start a build run)
- [ ] A Linear new-work event produces a notice only
- [ ] Linear never dispatches a run; builds still require an Owner’s edit
- [ ] Selftest covers both paths
- [ ] `python3.12 selftest.py` passes (use 3.12; system python3 may lack tomllib)

## Research gaps to verify (ticket-pointers / seams §04)

- Run callback kind with short SAFE id → Slack ask/thread side map (Telegram callback_data limits)
- Buttons on Slack `"my work"` events from ticket 01
- Linear new-work producer (not Autopilot candidates / dispatch)
- Run tap → hub task only; never Autopilot claim/dispatch or `/harness:build`
- Hub slug rules: kebab-case, ≤4 words, no ticket ids (`SLUG_RE` / hub Usage)
- Selftest both paths (suggested cases in `tests.md`)

## Global constraints

- Ledger read-only — never write Autopilot ledger from Tower
- Prefer injectable fakes (no network / Keychain in selftest)
- Owner’s edit remains the only build trigger (Q4/Q19)
- Fix only ticket-04 gaps; do not rework Slack ingest sorting, free-text, PR-ready, shadow, or draft Send flows beyond what Run already shares

## Plan context (binding)

From `docs/plans/2026-11-autopilot-and-tower.md` / Q19:
- Tapping new work in Slack starts a hub task. A Linear ticket only produces a notice, and builds still need an Owner’s edit.
