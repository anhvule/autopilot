# Task 04 report — Slack Run → hub task; Linear notice only (gap review)

**Status:** DONE (gap fix + code-review cleanup)
**Branch:** `ticket/04-tower-new-work-slack-run-linear-notice` (implementation commit `258f3cf` on integrate)
**Commits:** SDD gap-review package + `slug_from_ask` fix so Run taps with tracker ids still create hub tasks

The research pack describes the tree *before* ticket 04. That work already landed in `258f3cf` and remains intact through later M3/M4 commits on integrate (draft Send buttons sit beside Run). Review against §04 found behavior correct except hub slug rejection when the Slack ask embeds a tracker id.

## What I found vs research gaps

| Research gap (§04) | Current code |
|---|---|
| No Run callback kind; short id → Slack ask | `store_run_ask` / `load_run_ask` under `~/.harness/tower/run_asks/<SAFE8>.json`. Buttons use `run\|{rid}` (well under Telegram’s 64-byte limit). |
| Buttons on Slack `"my work"` | `slack_events` attaches `("Run", f"run\|{rid}")` (with Send / Don't send from ticket 06). |
| Linear new-work producer | `LinearNotice.pull` lists assignee unstarted/backlog issues; `linear_events` builds notice-only events. Wired from `main` when `linear_notices` or `TOWER_LINEAR_OWNER` is set. |
| Run → hub only; never build/claim | `handle_run_tap` runs `hub.py new <slug> --kind investigate <ask>` with cwd `hub_root`. No Autopilot / `/harness:build` argv. |
| Hub slug: kebab ≤4 words, no ticket ids | Was broken: `slug_from_ask("please fix ENG-123 flaky…")` → `please-fix-eng-123`, which hub rejects. **Fixed:** drop digit-only tokens (and fall back to `slack-ask` if a ticket shape remains). Ask text still passed verbatim to hub. |
| Selftest both paths | `test_my_work_slack_offers_a_run_button`, `test_run_tap_starts_a_hub_task_not_a_build`, `test_linear_new_work_is_notice_only_with_no_run`, `test_linear_never_dispatches_a_run`, plus new ticket-id slug case. |

Suggested cases from `tests.md`:

- Slack event buttons include Run — met.
- Run tap calls `hub new` (fake_run) not build — met.
- Linear event text-only, no Run — met.

Acceptance:

- Slack “my work” events include a Run button. Met.
- Tapping Run starts a hub task (not a build). Met (fake_run argv + real hub.py for ticket-id ask).
- Linear new-work is notice only. Met (`buttons: []`).
- Linear never dispatches a run. Met (forged `run\|missing` is a no-op; notices have no Run).
- Selftest covers both paths. Met.
- `python3.12 selftest.py` passes. Met (below).

## What I fixed

- `slug_from_ask` drops digit-only tokens so tracker ids in the ask do not land in the hub slug.
- Added `test_run_tap_ask_with_a_ticket_id_still_starts_a_hub_task` (real `hub.py`) as the independent proof; asserts the task dirname is `please-fix-eng-flaky` (no ticket shape) while `ENG-123` remains in inputs.
- Code-review: removed a dead post-strip ticket-regex fallback that could never match after digit tokens were dropped.

## Tests

- Focused ticket-04 tower cases → 6 tests, OK
- `python3.12 selftest.py` → exit 0 (~49s)

## Files changed

- `tower/tower.py` — `slug_from_ask` hub-safe slugs
- `tower/selftest.py` — ticket-id Run tap case
- SDD package: brief, review diff, this report, progress ledger

## Self-review

- Checked Run store/tap, Linear notice producer, and hub slug rules against the brief, not against a greenfield reading of the old “missing seams” list.
- Did not touch Slack Haiku sort, free-text Sonnet, PR-ready handoff, shadow gating, or draft Send beyond the shared my_work button row.
- Ask text still reaches hub inputs verbatim (including `ENG-123`); only the slug is sanitized.
- Did not add Autopilot dispatch hooks or a Linear Run button.

## Concerns

None that fail ticket 04.
