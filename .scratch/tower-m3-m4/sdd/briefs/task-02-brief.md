# Task 02 — Free-text read-only Sonnet (research-pack gap review)

**Mode:** Already implemented (tip was `17ef459`, now fast-forwarded with integrate including `bf87ab4` agent/markers fixes). **Do not greenfield.** Review against the research pack and fix only what is missing or wrong.

**Source of truth (read in order):**
1. `.scratch/tower-m3-m4/research/overview.md`
2. `.scratch/tower-m3-m4/research/ticket-pointers.md` (section ## 02)
3. `.scratch/tower-m3-m4/research/seams.md` (section ## 02)
4. `.scratch/tower-m3-m4/research/files.md`
5. `.scratch/tower-m3-m4/research/tests.md`
6. Acceptance checklist: `.scratch/tower-m3-m4/issues/02-tower-free-text-readonly-sonnet.md`

**Work location**
- Worktree: `/Users/jackle/Documents/autopilot/.worktrees/ticket-02-tower-free-text-readonly-sonnet`
- Branch: `ticket/02-tower-free-text-readonly-sonnet` (at integrate tip after FF)

## Acceptance (must hold)

- [ ] Owner free-text in the configured chat produces an answer from a read-only Sonnet agent
- [ ] A Tower guard hook refuses every write and every outbound action from that agent
- [ ] Messages from any other chat id are still dropped
- [ ] Selftest proves a write attempt is refused end-to-end
- [ ] `python3.12 selftest.py` passes (use 3.12; system python3 may lack tomllib)

## Research gaps to verify (ticket-pointers / seams §02)

- `message.text` handler for owner free-text (non-callback)
- Sonnet agent spawn with tool allowlist + Tower session marker (`HARNESS_TOWER` / `.tower-session`)
- Tower-scoped guard distinct from build-run `remote_write_guard` — refuses every write and every outbound action (Q16)
- Selftest: fake agent / free-text path + Write/outbound → guard exit 2 (see `tests/test_guard.py` + tower selftest)
- Suggested cases from `tests.md`: owner free-text → answer path (fake agent); foreign chat ignored; Write/outbound attempt → guard blocks

## Global constraints

- Ledger read-only — never write Autopilot ledger from Tower
- Prefer injectable fakes (no network / Keychain / live `claude` in selftest)
- Keep Tower-scoped guard separate from build-run remote write rules
- Ticket 06 M4 Send-arm exception may already exist in `tower_readonly_guard` — do not rip it out; ticket 02 scope is free-text read-only refusal
- Fix only ticket-02 gaps; do not rework Slack ingest, PR-ready, Run, shadow, or draft Send flows unless required to keep free-text correct

## Plan context (binding)

From `docs/plans/2026-11-autopilot-and-tower.md`:
- Q16: Tower free-text answered by a read-only Sonnet agent; hook refuses every write and every outbound action.
- Vocabulary: CONTEXT.md (Tower, Owner, etc.)
