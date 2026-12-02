# Task 01 port report — Slack ingest review fixes onto integrate

**Status:** DONE_WITH_CONCERNS
**Branch:** `integrate/tower-m3-m4`
**Commit:** `b46f6e3` Tower: port Slack ingest review fixes onto integrate
**Not pushed.** Tickets 02–06 on this branch were left in place.

## What landed

Ported the approved review behavior from `30e3fe7` (`f43c14c`, `b31ca27`, `30e3fe7`) into current `tower/tower.py` without reverting free-text Sonnet, PR-ready enrichment, Run, Linear notice, shadow/live gate, or Slack reply drafts.

1. Mentions and history are keyed by channel **id**. Names resolve through `conversations.list`. `mute_channel` matches the display name or the id.
2. Mention search uses configured `slack_mention` (`<@U…>`), not `is:mention`.
3. `after:` is two UTC days before `slack_pulled_at`, so Slack’s exclusive date still includes the cursor day.
4. `conversations.history` sends `oldest` from `slack_pulled_at`.
5. A failed `conversations.list` does not cache an empty directory and re-raises. `run_pass` therefore does not advance `slack_pulled_at`. An id-configured channel aborts the Slack pass: no send, no `seen`, no stamp.
6. `should_open_slack` opens for a mention target, Keychain token, env token, or channels. `main` takes `slack_factory` and `token_lookup`.
7. Haiku accepts `my work` (and `my_work` / `mywork`) as `my_work`.
8. Drafts and Run asks store the channel **id** (so Send posts to the id). Phone text still uses the display name (`#eng`). Ticket 06 Send / Don't send / Run buttons stay on `my_work` events.

## Tests

Adapted the reference `ApiSlack` canned Web API cases onto integrate. `my_work` cases pass an explicit drafter so they do not shell out to Haiku. Existing fakes accept `oldest` / `mention` and still key plain `eng` strings, so 02–06 assertions stay on channel name `eng`.

- `python3.12 tower/selftest.py` — 56 tests, OK (0.251s)
- `python3.12 selftest.py` — 176 tests, OK (49.610s)

TDD: the new cases were added first. `test_a_failed_channel_list_is_not_cached_and_does_not_advance_the_stamp` did not raise and fell through into the reply drafter (hung on the Haiku CLI) until the list-failure abort landed. Full tower suite then went green, then the root suite.

## Files

| File | Role |
|---|---|
| `tower/tower.py` | Channel-id ingest, mention query, list-failure abort, `should_open_slack` |
| `tower/selftest.py` | `ApiSlack` cases plus `my work` Haiku acceptance |

Not committed: `.scratch/`, `.superpowers/sdd/progress.md`, the worktree gitlink.

## Concerns

1. A `conversations.list` failure aborts the whole `run_pass` tick, including ledger, clarify, and Linear notices, because the error is re-raised before the send loop. The stamp stays put, so the next tick retries. That matches the approved reference.
2. History and search are still capped at 20 messages with no pagination (same as `30e3fe7`). A busy channel can skip older messages inside the window.
3. `search.messages` still needs a user token. The code does not check token type.
4. Send’s confirmation text is `sent to #{channel}` where `channel` is now the id (`C…`), not the display name. The post target is the id, which is what `chat.postMessage` needs.
