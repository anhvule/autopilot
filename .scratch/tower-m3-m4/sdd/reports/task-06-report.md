# Task 06 report — Slack reply drafts / first outward write (gap review)

**Status:** DONE (one docs gap)
**Branch:** `ticket/06-tower-slack-reply-drafts` (implementation commit `2803614`, tip reset onto ticket/05 + this SDD package)
**Commits:** REPO_OVERVIEW Tower section + this SDD report / progress

The research pack describes the tree *before* ticket 06. Draft store, Send / Don't send taps, `Slack.post`, Send-armed guard, ADR 0003, and the “nothing sends without a tap” selftests already landed in `2803614` (with later guard/marker polish). Review against §06 and the acceptance checklist found the required behavior present; `docs/REPO_OVERVIEW.md` still listed Tower state without `drafts/` / `run_asks/` and understated the Send / Don't send surface.

## What I found vs research gaps

| Research gap (§06) | Current code |
|---|---|
| Draft generation, storage, Slack post API | `draft_slack_reply` / `make_reply_drafter` (Haiku); `store_draft` / `load_draft` / `drop_draft` under `~/.harness/tower/drafts/`; `Slack.post` → `chat.postMessage`. |
| Guard: owner-approved Send vs autonomous write | `arm_slack_send` / `.tower-slack-send` + `HARNESS_TOWER_SLACK_SEND`; `tower_readonly_guard` allows Slack write tools only while armed. |
| Selftest “nothing sends without a tap” | `test_nothing_sends_to_slack_without_a_send_tap`, `test_send_tap_posts_draft_once_and_dont_send_drops`, `test_my_work_slack_reaches_phone_with_draft_send_buttons`, `test_tower_slack_write_needs_an_owner_send_arm`. |
| ADR for breaking “Tower writes nowhere” | `docs/adr/0003-tower-first-outward-slack-write.md`; CONTEXT / README / plan ops already point at it. |
| Must not send during shadow | `main` skips `poll` while shadowing; Send taps only run live. Shadow still drafts for cost metering. |

Suggested cases from `tests.md`:

- Draft shows Send / Don't send — met.
- Without Send, Slack post never called — met.
- Send posts once; Don't send drops — met.

Acceptance:

- Drafted Slack reply reaches the phone with Send and Don't send — met.
- Only Send posts; Don't send drops — met.
- Guard + selftest prove nothing sends without a tap — met.
- ADR records the first outward write — met.
- `python3.12 selftest.py` passes — verified below.

## What I fixed

- Updated `docs/REPO_OVERVIEW.md` Tower state to include `drafts/`, `run_asks/`, `slack_pulled_at`, and spell out Send / Don't send on `"my work"` notices.

## Tests

- `python3.12 tower/selftest.py` → Ran 58 tests, OK
- `python3.12 selftest.py` → Ran 178 tests, OK (~48s)

## Files changed

- `docs/REPO_OVERVIEW.md` — Tower section aligned with M4 draft store + Send gate
- SDD package: this report, progress ledger

## Self-review

- Checked `slack_events` buttons, `handle_send_tap` / `handle_nosend_tap`, `arm_slack_send`, guard Send arm, ADR 0003, and docs against the brief — not a greenfield reading of the old “missing seams” list.
- Did not change draft rates, poll-in-shadow, or the direct `Slack.post` path (guard arm remains for MCP Slack writes).
- No new production code; behavior was already gated and tested.

## Concerns

None that fail ticket 06.

Shadow week still generates and stores drafts (for `cost.log`) while `poll` is off, so Send taps wait until live — intentional per ticket 05 / shared risks.
