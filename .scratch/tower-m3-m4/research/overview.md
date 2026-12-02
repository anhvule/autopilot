# Tower architecture today (M3 core shipped)

Research snapshot for M3 remainder + M4. Sources: `tower/tower.py`, `tower/selftest.py`, plan `docs/plans/2026-11-autopilot-and-tower.md`, vocabulary `CONTEXT.md`.

## Role

Tower is the owner's phone channel (private Telegram bot). It carries Needs-you items, clarify questions, and PR-ready notices; spots new work in chat/trackers; **sends nothing outward** and **starts nothing without a tap** (CONTEXT.md). It is its own process on the same Mac; **reads the Autopilot ledger and never writes it** (Q20).

## Layout

| Path | Role |
|---|---|
| `/Users/jackle/Documents/autopilot/tower/tower.py` | CLI + all Tower logic (~294 lines, single module) |
| `/Users/jackle/Documents/autopilot/tower/selftest.py` | Rule filter, dedupe, chat-id guard, clarify/mute taps on fakes |
| `~/.harness/tower/` (or `$HARNESS_HOME/tower/`) | Machine state |
| Autopilot ledger at `~/.harness/autopilot/ledger.json` | Read-only input |

Tower state files:

- `config.toml` — `chat_id`, `interval` (default 60s), `shadow` (default **True**), optional `clarify_globs`, `hub_root`
- `rules.toml` — append-only `[[rule]]` rows (`add` / `cancel`)
- `seen.log` — whitespace-separated event keys (check-once / dedupe across restarts)
- `shadow.log` — lines of what would have been sent when shadow is on

CLI: `tower.py run [--once] [--shadow] | check | rules [list \| add \<kind\> \<value\> \| remove \<id\>]`.

There is **no** `skills/tower/` skill yet (unlike Autopilot's `/harness:autopilot`).

## Key modules (in `tower.py`)

### Rules (append-only)

- Kinds: `mute_repo`, `mute_channel`, `mute_keyword`
- `read_rules` — active = every `add` not cancelled by a later `cancel`
- `append_rule` — always appends; never rewrites the file
- `muted(event, rules)` — first matching rule id, or None; **`urgent` events are never muted** (Needs-you / clarify)

### Event sources (today)

Only two producers feed `run_pass`:

1. **`ledger_events(ledger_path)`** — tickets whose ledger `status` is in `NOTICE = {blocked→"needs you", delivered→"PR ready", failed→"failed", lost→"lost"}`. Text is currently `{label} · {detail or tid}`. Quiet notices get a Mute-repo button; blocked gets none.
2. **`clarify_events(patterns)`** — hub clarify files matching `clarify_globs`; questions with `status: NEEDS-OWNER`; one Telegram button per option (`ans|slug|ticket|qid|idx`).

**Not implemented yet:** Slack pull, Linear new-work notices, gh-driven events, free-text Sonnet answers, Run buttons, Slack reply drafts, enriched PR-ready (title + handoff verdict + link as structured fields).

### Cadence / pass

`main` loop: load config → each tick call `run_pass` → if not shadow, `poll` for button taps → sleep `interval` (or exit on `--once`).

`run_pass(cfg, sender, shadow=True)` pipeline per event:

1. Skip if `key` already in `Seen` (`seen.log`)
2. Skip if `muted(...)`
3. Skip if not `still_true(...)` (re-check real state just before send)
4. Shadow: append to `shadow.log`; Live: `sender.send(chat_id, text, buttons)`
5. Always `seen.add(key)` after deciding to "send" (including shadow) — so shadow still dedupes

Default: **`shadow=True` in config and unless overridden**; `--shadow` forces shadow. Live Telegram object is only constructed when not shadowing.

### Dedupe

Event `key` shapes:

- Ledger: `ledger:{tid}:{status}:{sha1(detail)[:8]}` — new detail (new episode) → new key → re-notify
- Clarify: `clarify:{slug}:{ticket}:{qid}`

`Seen` reloads keys from disk each pass, so dedupe survives process restart.

### Still-true checks

- Clarify: question still `NEEDS-OWNER` in the clarify file
- Ledger: ledger ticket status still equals the event's status
- Any other `source`: currently `return True` (extension point for Slack/Linear)

### Chat-id guard

`from_owner(update, chat_id)` — only owner's chat may drive taps. `handle_update` returns None for foreign chats; `poll` advances offset past them anyway so they are never reprocessed.

Handled callback kinds today:

- `rule|add|…` / `rule|cancel|…` → append to `rules.toml`
- `ans|slug|ticket|qid|idx` → `hub.py clarify answer … --source "owner via Tower" --by owner`

**Free-text message bodies are ignored** (no branch for `message.text` without callback).

### Telegram

`Telegram` class: token from `TOWER_BOT_TOKEN` or Keychain service `harness-tower`; `sendMessage` with optional inline keyboard; `getUpdates` with timeout 0.

### Ledger notices (Needs-you / PR-ready)

Autopilot writes ledger `detail` strings such as:

- blocked: `"{tid} needs you: {waiting_reason}"`
- delivered: `"{tid} delivered {pr_url}"`

Tower prefixes with `needs you ·` / `PR ready ·`. Delivered notices do **not** yet pull PR title or handoff.md content; ledger does store `title` at claim time, and Autopilot config maps `repo` → checkout path for reading `task/<T>/handoff.md` if implementers choose that path.

## What M3 core already covers (out of ticket scope)

Rules, dedupe across restarts, chat-id guard, shadow mode, clarify buttons → hub answer, mute-rule taps, ledger Needs-you / bare PR-ready notices, ledger never written by Tower. Confirmed by `tower/selftest.py`.

## What remains (tickets 01–06)

| Ticket | Gap |
|---|---|
| 01 | Slack cadence ingest + Haiku sort + check-once, no inbox |
| 02 | Free-text → read-only Sonnet + Tower write/outbound guard |
| 03 | PR-ready: title + handoff verdict + link |
| 04 | Slack Run → hub task; Linear notice only |
| 05 | Shadow week → live sends + cost check + docs |
| 06 | Slack reply drafts Send/Don't send + ADR (first outward write) |
