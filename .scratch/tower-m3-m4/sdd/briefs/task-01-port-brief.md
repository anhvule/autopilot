# Port Task 01 review fixes onto integrate/tower-m3-m4

## Situation

- Branch `ticket/01-tower-slack-check-once-ingest` at `30e3fe7` has research-reviewed Slack ingest (Approved).
- `integrate/tower-m3-m4` already merged an older `f7cc8f0` ingest plus tickets 02–06.
- The three fix commits `f43c14c`, `b31ca27`, `30e3fe7` are NOT on integrate.

## Required behavior to port (from research + approved review)

1. Normalize Slack messages to channel **id** for keys; resolve names→ids via conversations.list; mute matches name or id.
2. Mention query uses configured `slack_mention` (`<@U…>`), not `is:mention`.
3. `after:` for search is **two UTC days before** the cursor so Slack’s exclusive `after:` still includes the cursor day.
4. History uses `oldest` from `slack_pulled_at`.
5. Failed `conversations.list` must not cache empty / must re-raise so `slack_pulled_at` does not advance; id-configured channels must **abort** the Slack pass (no send/seen/stamp) when the list fails.
6. `should_open_slack` opens for mention target / Keychain / env / channels.
7. Haiku accepts `my work` as my_work.
8. Tests via ApiSlack / canned Web API covering the above.

## Constraints

- Preserve tickets 02–06 behavior already on integrate (free-text Sonnet, PR-ready enrichment, Run button, Linear notice, shadow/live gate, Slack reply drafts + ADR).
- Prefer surgical port into current `tower/tower.py` + `tower/selftest.py`; do not revert later tickets.
- Use `python3.12` for tests.
- Work in `/Users/jackle/Documents/autopilot` on `integrate/tower-m3-m4`.
- Research SoT: `.scratch/tower-m3-m4/research/`
- Reference implementation: worktree `.worktrees/01-tower-slack-check-once-ingest` at 30e3fe7
