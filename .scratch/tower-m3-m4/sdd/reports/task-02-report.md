# Task 02 report — Free-text read-only Sonnet (gap review)

**Status:** DONE (no gaps)
**Branch:** `ticket/02-tower-free-text-readonly-sonnet` at `f09c1dd`
**Commits:** none (no code changes)

The research pack describes the tree *before* ticket 02. That work already landed in `17ef459` and was tightened in `bf87ab4` (real Read/Grep/Glob agent session, shared markers, tower selftest write refusal). Later tickets left the free-text path in place, including the M4 Send-arm exception inside `tower_readonly_guard`. Review against §02 and the acceptance checklist found the required behavior present and correct.

## What I found vs research gaps

| Research gap (§02) | Current code |
|---|---|
| No `message.text` handler | `handle_update` returns None unless `from_owner`. Callbacks stay on the tap path. A non-empty `message.text` goes to `ask` or `ask_sonnet`. `poll` sends that reply to `cfg["chat_id"]` and still advances the offset for foreign chats. |
| No Sonnet spawn / tool allowlist / session marker | `ask_sonnet` runs `claude -p` with `--model` default `claude-sonnet-5-5`, `--agent tower-answer`, `--agents` (prompt from `agents/tower-answer.md`), `--tools Read,Grep,Glob`. Cwd is `free_text_session()` (`~/.harness/tower/sessions/free-text/.tower-session`). Env sets `HARNESS_TOWER=1`. `run=` is injectable. |
| `remote_write_guard` is build-run only | `tower_readonly_guard` is separate and runs first. It fires only when `HARNESS_TOWER=1` or cwd has `.tower-session`. It refuses `Write`/`Edit`/`MultiEdit`/`NotebookEdit`, all `Bash`, and non-read `mcp__*` tools. `remote_write_guard` is unchanged (Linear/Slack writes inside an active harness run). |
| No end-to-end write-refusal selftest | `tower/selftest.py` `test_free_text_write_refusal_end_to_end_via_tower_session` drives `hooks/guard.py` with the real free-text session: Write and Bash exit 2; Read exits 0. `tests/test_guard.py` `test_tower_session_refuses_writes_and_outbound` blocks Write, Edit, Bash, Slack post, Linear save on a `.tower-session` cwd, allows Read and Slack search, and allows Write when cwd is not a tower session. |

Suggested cases from `tests.md`:

- Owner free-text → answer path (fake agent): `test_owner_free_text_is_answered_by_the_readonly_agent`
- Foreign chat ignored: `test_free_text_from_other_chats_is_dropped` (plus existing `test_chat_id_guard_drops_other_chats`)
- Write/outbound → guard blocks: tower selftest (Write/Bash via the session) and `tests/test_guard.py` (Write/Edit/Bash/MCP outbound)

Acceptance:

- Owner free-text in the configured chat produces an answer from a read-only Sonnet agent. Met (`handle_update` → `ask_sonnet`, model and tool allowlist above).
- A Tower guard hook refuses every write and every outbound action from that agent. Met (`tower_readonly_guard`; agent tools are Read, Grep, Glob only).
- Messages from any other chat id are still dropped. Met (`from_owner` before the text branch).
- Selftest proves a write attempt is refused end-to-end. Met (session path + guard exit 2).
- `python3.12 selftest.py` passes. Met (below).

M4 Send-arm exception is still in `tower_readonly_guard`: a Slack write tool is allowed only when `.tower-slack-send` or `HARNESS_TOWER_SLACK_SEND=1` is armed. Free-text does not arm that gate (`arm_slack_send` uses `sessions/slack-send`, not the free-text cwd). Slack writes from a free-text session stay refused. Ledger writes were not added; `record_cost("reply")` appends `~/.harness/tower/cost.log` only.

## What I fixed

No gaps. No code changes.

## Tests

- `PYTHONPATH=tests python3.12 -m unittest` on `test_tower_session_refuses_writes_and_outbound`, `test_tower_slack_write_needs_an_owner_send_arm`, `test_tracker_and_chat_writes_are_refused_inside_a_run`, `test_rules_other_than_secrets_stay_out_of_other_repos` → 4 tests, OK
- `python3.12 tower/selftest.py -k free_text -k ask_sonnet -k readonly -k chat_id_guard -k ledger_is_never` → 6 tests, OK
- `python3.12 selftest.py` → Ran 176 tests, OK (50.7s)

Git clone inside `Repo()` needs unsandboxed permissions; the full suite was run that way.

## Files changed

None.

## Self-review

- Checked the handler, spawn, markers, guard, hooks matcher, agent file, and both test modules against the brief, not against a greenfield reading of the old “missing seams” list.
- Did not touch Slack ingest, PR-ready, Run, shadow gating, or draft Send.
- Did not remove the M4 exception.
- Confirmed build-run remote-write tests still pass beside the tower tests, so the two guards stay distinct.
- No commit, because there was nothing to commit.

## Concerns

None that fail ticket 02.

Free-text is answered on the live `poll` path. `main` still skips `poll` while shadowing, same as clarify and Send taps. That is the ticket 05 shadow gate; turning poll on in shadow would change those other flows, so it was left alone. `handle_update` itself answers owner text whenever it is called.

MCP tools whose last segment matches the shared read-verb pattern (get/list/search/read/fetch/find/query/view/download) stay allowed in a tower session. That matches `test_tower_session_refuses_writes_and_outbound` (`mcp__slack__search_messages` allowed; post/save blocked). WebFetch and WebSearch are not in the hook matcher and are not in the agent allowlist (`--tools Read,Grep,Glob`).
