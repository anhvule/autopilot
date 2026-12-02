# Ticket 01–06: entry points and gaps

Blocked-by graph: **01 → 04**; **01+02+03+04 → 05 → 06**. 01–03 can start in parallel; 04 waits on Slack events from 01.

---

## 01 — Slack check-once ingest

**Entry points (existing):**

- `tower/tower.py` → `run_pass` — concatenate new Slack events with `ledger_events` + `clarify_events`
- `Seen` / `seen.log` — check-once keys
- `muted` — `mute_channel`, `mute_keyword` already defined
- `still_true` — default `True` for non-ledger/clarify sources
- `load_config` / `~/.harness/tower/config.toml` — extend for channels + cadence
- Plan Q17: mentions + configured channels; Haiku sort; 15-minute pull; kept nowhere

**Gaps:**

- No Slack client, token/config, or channel allowlist
- No Haiku sorter or AI config slot under Tower
- No Slack event producer; nothing marks silent events as "checked" without an inbox
- Tower `interval` (60s) vs Slack 15m — need separate schedule or skip-until
- Selftest coverage for sort / dedupe / kept-nowhere

---

## 02 — Free-text read-only Sonnet

**Entry points:**

- `from_owner`, `poll`, `handle_update` — owner-only gate; free-text currently ignored
- `Telegram.updates` / message payloads
- `hooks/guard.py` + `tests/test_guard.py` — pattern for refusing tools (exit 2)
- `agents/*.md` — Sonnet model frontmatter pattern
- Autopilot `ai.claude.cmd` — CLI invoke pattern to mirror

**Gaps:**

- No `message.text` handler
- No Sonnet agent spawn / tool allowlist / Tower session marker
- Existing `remote_write_guard` only fires inside **build runs** with Linear/Slack MCP names — not a general "refuse every write and outbound" Tower guard
- Selftest proving write attempt refused end-to-end for Tower agent

---

## 03 — PR-ready handoff verdict

**Entry points:**

- `ledger_events` — builds PR-ready text from ledger `detail` only today
- Ledger fields: `title` (set at claim in `autopilot.py`), `repo`, `detail` (`"{tid} delivered {pr}"`)
- Handoff on disk: `{repos[repo].path}/task/{tid}/handoff.md` — `## Needs you` / `## Decided for you` (`run-files.md`)
- `harness.sections` / handoff checkers in `harness.py` — possible reuse for parsing
- Autopilot `watcher_state` exposes `pr` URL but not title/verdict; Tower does not call it yet

**Gaps:**

- Message shape is bare `PR ready · {detail}` — no structured title / verdict / link
- Tower does not read Autopilot `config.toml` for repo paths or open handoff.md
- No defined "verdict" field — implementers must map handoff sections (e.g. Needs-you one-liner or "Nothing needs you. Good to ship.") without inventing content when missing
- Selftest for enriched shape + graceful degrade

---

## 04 — New work: Slack Run → hub task; Linear notice only

**Blocked by:** 01.

**Entry points:**

- Slack `"my work"` events from 01 — attach buttons
- Clarify tap pattern: `handle_update` + `subprocess` to `skills/hub/scripts/hub.py`
- `hub.py cmd_new` — `new <slug> --kind … --ask-file|ask`; needs `hub_root` / cwd with `hub.toml`
- `cfg["hub_root"]` already used for clarify answers
- `trigger.py` / Autopilot pickup — **do not** start builds; Owner's edit remains the only build trigger (Q4/Q19)
- Ledger mute-button callback style: short `callback_data` with `SAFE` tokens

**Gaps:**

- No Run callback kind; no mapping from short button id → Slack ask/thread (Telegram callback_data length limits)
- No Linear new-work event source in Tower (Autopilot Linear client lists ready candidates, not "new ticket for notice")
- Must prove Linear path has **notice only** (no Run that dispatches `/harness:build`)
- Selftest both paths

---

## 05 — Shadow week then live sends

**Blocked by:** 01–04.

**Entry points:**

- `load_config` default `shadow: True`
- CLI `--shadow`; `main` combines flag + config
- `run_pass` shadow.log vs `sender.send`
- `poll` disabled while shadowing (no live taps until live)
- `tower/selftest.py` `test_shadow_mode_logs_and_sends_nothing`
- Plan cost targets: ~$0.004 quiet Slack check, ~$0.05 per reply
- Docs: `docs/REPO_OVERVIEW.md` Tower section; plan M3 "Done when"

**Gaps:**

- Ops procedure / docs for week-long shadow + cost comparison + flipping `shadow = false`
- Cost metering for Haiku/Sonnet not present
- Live Keychain/Telegram path still untested against network by design — keep fakes in selftest
- Confirm whether clarify/Run taps should work in shadow (today poll is off in shadow — owner cannot answer questions via Telegram until live)

---

## 06 — Slack reply drafts (first outward write)

**Blocked by:** 05.

**Entry points:**

- Button UX pattern from clarify / mute (`Telegram.send` inline keyboard)
- `handle_update` for Send / Don't send
- `hooks/guard.py` + ADR under `docs/adr/` (next: `0003-…`)
- CONTEXT.md / Q18: M3 writes nowhere — ADR must record the break
- Draft store under `~/.harness/tower/` (new) + `seen.log` for dropped drafts

**Gaps:**

- No draft generation, storage, or Slack post API
- No guard rule distinguishing "owner-approved Send" vs autonomous Slack write
- No selftest "nothing sends without a tap"
- No ADR yet
- Must not send during shadow; depends on live Telegram (05)

---

## Shared risks across tickets

1. **Monolithic `tower.py`** — all tickets land here unless split early; keep functions injectable for fakes.
2. **Telegram `callback_data` 64-byte limit** — Run/Send flows need side storage keyed by short ids.
3. **Shadow disables `poll`** — M3 clarify/mute taps and M4 Send taps only work in live mode; shadow week only audits outbound notices.
4. **Ledger read-only** — never write Autopilot ledger from Tower; hub task creation writes hub disk only.
5. **Vocabulary** — builds still require Owner's edit + Ready marker; Tower Run starts a **hub Task**, not a harness **Run**.
