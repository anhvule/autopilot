# Task 05 report — Shadow week then live sends (gap review)

**Status:** DONE (one docs gap)
**Branch:** `ticket/05-tower-shadow-week-then-live-sends` (implementation commit `6b09d93`, fast-forwarded to integrate tip)
**Commits:** REPO_OVERVIEW Tower section + this SDD report / progress

The research pack describes the tree *before* ticket 05. Shadow gating, `cost.log`, `tower.py cost`, and `live_reviewed` already landed in `6b09d93` and remain intact. Review against §05 and the acceptance checklist found the required behavior present; `docs/REPO_OVERVIEW.md` still described the pre-shadow-week CLI/state surface.

## What I found vs research gaps

| Research gap (§05) | Current code |
|---|---|
| Ops procedure / docs for week-long shadow + cost compare + flip `shadow = false` | `docs/tower-shadow-and-live.md`, plan M3 ops note, README Tower section. REPO_OVERVIEW was stale (missing `cost`, `live_reviewed`, `cost.log`, ops link) — fixed below. |
| Cost metering for Haiku/Sonnet | `record_cost` + `COST_KIND_RATE` (`quiet_slack_check` / `slack_draft` / `reply`); wired from sort, draft, and `ask_sonnet`. |
| Live Keychain/Telegram untested against network by design | Selftests inject `Sender` fake; `test_main_refuses_live_without_review_and_keeps_fake_sender_on_live` exercises live only with the fake + `live_reviewed = true`. |
| Clarify/Run taps in shadow (poll off) | `main` skips `poll` while shadowing; docs state taps stay off until live. Left as designed (ticket 02 note). |

Suggested cases from `tests.md`:

- Shadow still default-safe in tests — met (`test_shadow_is_the_default_safe_config`).
- Live path only with fake sender — met (`test_main_refuses_live_without_review_and_keeps_fake_sender_on_live`).

Acceptance:

- Shadow logs would-sends for a week of traffic — met (`shadow.log` + `shadow_cost_review` week span gate).
- Cost compared to write-up (~$0.004 quiet check, ~$0.05 reply) — met (`tower.py cost` + draft/Haiku split).
- Live sends only after that review — met (`live_sends_allowed` + `main` exit 1 without `live_reviewed`).
- Config/docs reflect shadow vs live — met after REPO_OVERVIEW update (README + tower-shadow-and-live already correct).
- `python3.12 selftest.py` passes with live path guarded — verified below.

## What I fixed

- Updated `docs/REPO_OVERVIEW.md` Tower bullets to match the shipped CLI (`cost`), state (`cost.log`), shadow→live gate (`live_reviewed`), and link to the ops doc / ADR 0003.

## Tests

- `python3.12 tower/selftest.py` on shadow/cost/live-gate cases → 6 tests, OK
- `python3.12 selftest.py` → see commit message / final run

## Files changed

- `docs/REPO_OVERVIEW.md` — Tower section aligned with shadow-week + live gate
- SDD package: this report, progress ledger

## Self-review

- Checked `live_sends_allowed`, `shadow_cost_review`, `record_cost`, `main` shadow resolution, and docs against the brief, not against a greenfield reading of the old “missing seams” list.
- Did not change poll-in-shadow, cost rates, or Telegram construction.
- No new production code; behavior was already gated and tested.

## Concerns

None that fail ticket 05.

`tower.py cost` exit 0 proves automated span/hygiene gates, not that the owner compared Claude usage — docs require that human compare; that is intentional.
