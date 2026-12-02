# How Tower / plugin selftests work

## Root runner

`/Users/jackle/Documents/autopilot/selftest.py`:

1. Discovers `unittest` under `tests/` via `defaultTestLoader.discover`
2. Loads `autopilot/selftest.py` and `tower/selftest.py` **by file path** (`importlib.util.spec_from_file_location`) so both can be named `selftest.py` without colliding
3. Runs one suite; exits 0 iff successful

**House rule (plan):** every change ends with:

```bash
cd /Users/jackle/Documents/autopilot && python3 selftest.py
```

Component-only (faster while iterating):

```bash
python3 -m unittest tower.selftest   # fails: package not on path that way
python3 /Users/jackle/Documents/autopilot/tower/selftest.py
python3 -m unittest tests.test_guard
```

Prefer root `selftest.py` before claiming done.

## `tower/selftest.py` patterns

Setup:

- `tempfile.TemporaryDirectory` → set `HARNESS_HOME` so tower/autopilot paths stay sandboxed
- Write fake `autopilot/ledger.json` under that home
- `Sender` fake: records `(chat_id, text)` — **does not currently capture `buttons`** (extend if tests assert Run/Send keyboards)
- Call `tw.run_pass(cfg, sender, shadow=…)` directly; avoid live Telegram/Keychain

What is already covered:

| Area | Test |
|---|---|
| Ledger Needs-you + PR-ready to owner chat | `test_blocked_and_delivered_are_sent_to_the_owner_chat_only` |
| Dedupe + new episode | `test_dedupe_survives_a_restart_and_a_new_episode_is_sent_again` |
| Rules filter + cancel append | `test_rules_filter_before_sending_and_removal_is_a_new_line` |
| Still-true stale ledger | `test_a_stale_event_is_dropped_by_the_real_state_check` |
| Shadow logs, no send | `test_shadow_mode_logs_and_sends_nothing` |
| Chat-id guard | `test_chat_id_guard_drops_other_chats` |
| Ledger never written | `test_the_ledger_is_never_written` |
| Clarify buttons + hub answer via `fake_run` | `test_a_needs_owner_question…`, `test_a_tap_answers_through_hub…` |
| Unsafe/foreign taps | `test_taps_from_other_chats…`, rule tap tests |
| Needs-you never muted; mute buttons | `test_rules_never_mute…`, `test_quiet_notices_offer_a_mute_button…` |

Hub fixture helper: writes `hub/tasks/<slug>/clarify/<T>.md` with NEEDS-OWNER and sets `cfg["hub_root"]` + `clarify_globs`.

## Autopilot fake pattern (to copy for Slack/Linear deps)

`/Users/jackle/Documents/autopilot/autopilot/selftest.py` injects a `Fake` deps object (`terminal`, `linear`, `harness_state`, …) into `Pass`. Tower today injects only `sender` into `main`/`run_pass` and `run=` into `handle_update`. For Slack/Haiku/Sonnet, prefer the same style: optional callable/client parameters with fakes in selftest (no network, no Keychain, no `claude` CLI).

## Guard tests

`/Users/jackle/Documents/autopilot/tests/test_guard.py` + `tests/support.py`:

- `Repo()` builds a temp harness checkout and run
- `r.guard(tool, inp, cwd=…)` pipes a PreToolUse JSON event into `hooks/guard.py`
- Assert exit code 2 + stderr message

Use this for ticket 02 (write refused) and ticket 06 (Slack post tool refused without Send / allowed only on the gated path). Tower free-text sessions may need a distinct cwd/marker so build-run rules and Tower rules do not confuse each other.

## Suggested new Tower selftest cases (by ticket)

| Ticket | Fake-based cases |
|---|---|
| 01 | Haiku sort my-work vs silent; silent still recorded as seen / not re-pulled; channel allowlist; mute_channel; survivors hit shadow/send |
| 02 | Owner free-text → answer path (fake agent); foreign chat ignored; Write/outbound attempt → guard blocks |
| 03 | Delivered message includes title, verdict snippet, link; missing handoff omits verdict without fabricating |
| 04 | Slack event buttons include Run; Run tap calls `hub new` (fake_run) not build; Linear event text-only, no Run |
| 05 | Shadow still default-safe in tests; live path only with fake sender |
| 06 | Draft shows Send/Don't send; without Send, Slack post never called; Send posts once; Don't send drops |

## Proof discipline

Tickets require `python3 selftest.py` passes. No live Linear/Slack/Telegram in CI-style selftest — same as Autopilot selftest docstring: "no Linear, no tmux, no gh".
