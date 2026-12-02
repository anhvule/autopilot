# Public seams / interfaces for tickets 01–06

Interfaces implementers should extend or call. Paths under `/Users/jackle/Documents/autopilot/` unless noted.

## Event dict (Tower-internal, de facto public)

Produced by source functions, consumed by `run_pass` / `muted` / `still_true` / Telegram send:

| Field | Meaning |
|---|---|
| `key` | Stable id for `seen.log` |
| `source` | e.g. `ledger`, `clarify` (future: `slack`, `linear`, …) |
| `urgent` | If true, rules never mute |
| `text` | Message body |
| `buttons` | `list[(label, callback_data)]` |
| `repo` / `channel` / `text` | Used by mute kinds |
| `ticket`, `status`, `path`, `qid`, `slug` | Source-specific for still-true / taps |

**Extension pattern:** add a producer → concatenate into `run_pass`'s event list → optionally specialize `still_true` / `handle_update` for new callback prefixes.

---

## 01 — Slack ingest + Haiku sort

**Missing seams (must invent):**

- Config keys under `~/.harness/tower/config.toml` for Slack token/workspace, watched channels, mention target, Slack poll interval (plan Q17: every **15 minutes**; Tower's main `interval` today defaults to 60s and also drives Telegram poll).
- Slack pull client (no Slack code in-repo today; Autopilot has Linear GraphQL only).
- Haiku sorter: likely subprocess/`claude` CLI or Anthropic API with a pinned Haiku model — mirror Autopilot's `[ai.claude]` slot pattern in `autopilot/autopilot.py` `DEFAULTS["ai"]`.
- Event shape after sort: only `"my work"` becomes Tower events; `"silent"` must still mark `seen` (or equivalent) so the event is **checked once and kept nowhere** (no Slack inbox file).

**Existing hooks to wire into:**

- `run_pass` event loop — append Slack survivors after rules/still_true/shadow path
- `Seen` / `seen.log` — dedupe keys like `slack:{channel}:{ts}` (or message id)
- `muted` — `mute_channel` / `mute_keyword` already match `channel` and `text`
- `still_true` — currently `True` for non-ledger/non-clarify; Slack may need "message still exists / still relevant" or stay True if check-once + seen is enough

---

## 02 — Free-text read-only Sonnet + guard

**Existing:**

- `from_owner` / `poll` / `handle_update` — owner-only; free-text not handled
- `hooks/guard.py` + `hooks/hooks.json` — PreToolUse for Bash/file/MCP tools; `remote_write_guard` blocks Linear/Slack **writes inside a harness run** (`harness.active_runs`), not a Tower agent session
- Agent frontmatter pattern: `agents/*.md` with `model: claude-sonnet-5-5`

**Missing seams:**

- Branch in `handle_update` or `poll` for `message.text` (non-callback) from owner chat
- Spawning a read-only Sonnet agent (CLI + tool allowlist / settings deny writes)
- A **Tower-scoped** guard: plan Q16 — "hook that refuses every write and every outbound action". Options: (a) extend `hooks/guard.py` with a Tower-mode env flag / cwd marker, (b) separate `hooks/tower_guard.py` registered when Tower agent runs, (c) deny list in Claude settings for that session. Existing `remote_write_guard` is **run-scoped**, not Tower-scoped.
- Selftest seam: fake agent that attempts Write/Bash outbound and expects exit 2 from the guard (see `tests/test_guard.py` + `tests/support.py` `Repo.guard`)

---

## 03 — PR-ready title + handoff verdict + link

**Existing data:**

- Ledger record on claim: `title`, `repo`, later `detail` like `"A-3 delivered https://…"`
- Autopilot `Deps.harness_state` → `{status, waiting, waiting_reason, pr, done}` — **no title, no handoff**
- Handoff file: `task/<T>/handoff.md` with `## Needs you` and `## Decided for you` (`skills/build/references/run-files.md`); "verdict" is not a named field — practical extraction is Needs-you summary or the `Nothing needs you. Good to ship.` line
- Autopilot config `repos.<name>.path` — locate handoff on disk (Tower currently does **not** load Autopilot config)

**Existing Tower seam:**

- `ledger_events` text/buttons construction — enrich here (or a helper called from it)
- Graceful degrade: missing handoff / missing sections → omit verdict, do not invent

---

## 04 — Slack Run → hub task; Linear notice only

**Hub task creation (exists):**

- `skills/hub/scripts/hub.py` `cmd_new`: `hub new <slug> --kind {answer|investigate|spec} [--ask-file|ask words]`
- Requires cwd / hub root with `hub.toml`; Tower already has `cfg["hub_root"]` for clarify answers
- Slug rules: kebab-case, ≤4 words, no ticket ids (`SLUG_RE`)
- Clarify answer pattern to copy: `handle_update` → `subprocess.run([python, HUB, …], cwd=hub_root)`

**Missing:**

- Callback kind for Run, e.g. `run|…` carrying Slack thread pointer / ask text (Telegram `callback_data` is short — may need a side map under `~/.harness/tower/` keyed by short id, similar to seen keys)
- Buttons on Slack `"my work"` events from ticket 01
- Linear new-work **producer** — no Linear polling in Tower today; Autopilot `Linear.candidates` is Owner's-edit pickup, not "new ticket notice". Must not call Autopilot dispatch / `trigger.check` success path as a build start
- Guarantee: Run tap → hub task only; never `autopilot` claim/dispatch or `/harness:build`

---

## 05 — Shadow week → live sends

**Existing:**

- `load_config`: `shadow` defaults True
- CLI `--shadow`; `main`: `shadow = a.shadow or cfg["shadow"]`
- `run_pass(..., shadow=)` writes `shadow.log` vs real send
- `poll` only runs when **not** shadow (live taps only in live mode)
- Selftest: `test_shadow_mode_logs_and_sends_nothing`

**Missing (ops/docs, not much new API):**

- Documented procedure: run shadow ≥1 week, cost compare (~$0.004 quiet Slack check, ~$0.05/reply), then set `shadow = false`
- Possibly cost accounting hooks when Haiku/Sonnet land (tickets 01–02)
- Keep tests asserting live path still uses fake sender / no network

---

## 06 — Slack reply drafts (M4, first outward write)

**Existing patterns to mirror:**

- Clarify buttons: Send / Don't send as `callback_data` kinds
- `handle_update` dispatch + owner chat guard
- Guard + selftest: prove no Slack post without Send tap
- ADR directory: `docs/adr/` next id `0003-…` (0001 shared core, 0002 goal-first)

**Missing:**

- Draft generation (likely tied to Slack `"my work"` / reply context from 01)
- Persistence of draft payload until tap (cannot put full draft in `callback_data`; need tower-local draft store)
- Slack **post** API call only on Send; Don't send drops + marks seen
- Guard rule: Tower process may call Slack write **only** after explicit Send callback — distinct from build-run `remote_write_guard` and from M3 "writes nowhere"
- ADR recording the policy break from CONTEXT / Q18

---

## Guard hook matrix (current vs needed)

| Scope | Today | Needed |
|---|---|---|
| Build run Linear/Slack MCP writes | `remote_write_guard` in `hooks/guard.py` | Keep |
| Tower free-text Sonnet | None | Refuse all writes + outbound (ticket 02) |
| Tower Slack Send tap | N/A (forbidden in M3) | Allow only after owner Send (ticket 06); selftest without tap |
