# Files implementers should touch (M3 remainder + M4)

Absolute paths. One-line notes. Prefer extending existing modules; new files only where a clear seam appears.

## Core Tower (primary)

| Path | Note |
|---|---|
| `/Users/jackle/Documents/autopilot/tower/tower.py` | All cadence, sources, rules, Telegram, pass, taps — main implementation surface for 01–06 |
| `/Users/jackle/Documents/autopilot/tower/selftest.py` | Fake-based tests for every new path; loaded by root `selftest.py` |

## Guard / hooks

| Path | Note |
|---|---|
| `/Users/jackle/Documents/autopilot/hooks/guard.py` | Extend or branch for Tower free-text refusal (02) and tap-gated Slack send (06) |
| `/Users/jackle/Documents/autopilot/hooks/hooks.json` | Only if a new hook command/matcher is registered for Tower sessions |
| `/Users/jackle/Documents/autopilot/tests/test_guard.py` | End-to-end guard exit-2 cases for new Tower rules |

## Hub (Run button → task)

| Path | Note |
|---|---|
| `/Users/jackle/Documents/autopilot/skills/hub/scripts/hub.py` | Call `new` from Tower taps; unlikely to need API changes if ask/slug/kind are supplied |
| `/Users/jackle/Documents/autopilot/tests/test_hub.py` | Only if hub CLI behavior changes for Tower-created tasks |

## Autopilot / ledger / handoff (PR-ready enrichment)

| Path | Note |
|---|---|
| `/Users/jackle/Documents/autopilot/autopilot/autopilot.py` | Ledger fields (`title`, `detail`, `repo`); optional: richer delivered detail — prefer Tower reading handoff instead of changing Autopilot |
| `/Users/jackle/Documents/autopilot/skills/build/scripts/harness.py` | `parse_clarify`, `watcher_state`, `handoff_problems` / handoff sections — reuse parsers; avoid writing run folders from Tower |
| `/Users/jackle/Documents/autopilot/skills/build/references/run-files.md` | Handoff shape for "verdict" extraction conventions |
| `/Users/jackle/Documents/autopilot/~/.harness/autopilot/config.toml` (machine) | Repo paths for locating `task/<T>/handoff.md` — may need Tower to read Autopilot config or duplicate path map in tower config |

## Machine config / state (not in git; document expected keys)

| Path | Note |
|---|---|
| `~/.harness/tower/config.toml` | Add Slack channels, tokens refs, AI models, `shadow`, `hub_root`, `clarify_globs`, intervals |
| `~/.harness/tower/rules.toml` | Existing mute rules; `mute_channel` becomes relevant once Slack events have `channel` |
| `~/.harness/tower/seen.log` | Dedupe keys for Slack/Linear/drafts |
| `~/.harness/tower/shadow.log` | Shadow week audit trail (05) |
| `~/.harness/tower/` draft store (new) | Short-id → Slack draft payload for Send taps (06); keep out of git |

## Docs / ADR / skill surface

| Path | Note |
|---|---|
| `/Users/jackle/Documents/autopilot/docs/plans/2026-11-autopilot-and-tower.md` | Settled Q14–Q20; M3/M4 acceptance |
| `/Users/jackle/Documents/autopilot/docs/REPO_OVERVIEW.md` | Tower section — update when Slack/live/docs land (05) |
| `/Users/jackle/Documents/autopilot/docs/adr/0003-*.md` (new) | M4 first outward Slack write (ticket 06) |
| `/Users/jackle/Documents/autopilot/CONTEXT.md` | Vocabulary; M4 may need a careful note that Tower can write Slack only after Send |
| `/Users/jackle/Documents/autopilot/README.md` | Optional Tower run instructions after live mode |
| `/Users/jackle/Documents/autopilot/skills/autopilot/SKILL.md` | Pattern for a future `/harness:tower` skill (none today) |
| New: `skills/tower/SKILL.md` | Optional operator skill for check/shadow/live — not required by tickets but mirrors Autopilot |
| New: `agents/tower-*.md` | Optional Sonnet/Haiku agent prompts if Tower shells out to Claude Code agents |

## Spec / tickets (reference only; already written)

| Path | Note |
|---|---|
| `/Users/jackle/Documents/autopilot/.scratch/tower-m3-m4/spec.md` | Scope boundary |
| `/Users/jackle/Documents/autopilot/.scratch/tower-m3-m4/issues/01-*.md` … `06-*.md` | Acceptance checklists |

## Test runner

| Path | Note |
|---|---|
| `/Users/jackle/Documents/autopilot/selftest.py` | Discovers `tests/` + loads `tower/selftest.py` by path — no change unless new component package |
| `/Users/jackle/Documents/autopilot/tests/support.py` | `Repo.guard` helper for hook tests |
| `/Users/jackle/Documents/autopilot/autopilot/selftest.py` | Fake pattern to copy for deps injection |

## Likely new modules (if `tower.py` grows)

| Path | Note |
|---|---|
| `/Users/jackle/Documents/autopilot/tower/slack.py` (optional) | Slack pull + post + fakes |
| `/Users/jackle/Documents/autopilot/tower/sort.py` (optional) | Haiku "my work" vs silent |
| `/Users/jackle/Documents/autopilot/tower/agent.py` (optional) | Free-text Sonnet invoke + read-only settings |
| `/Users/jackle/Documents/autopilot/hooks/tower_guard.py` (optional) | Separate PreToolUse if Tower mode must not share build-run logic |

Keep splitting optional until a second consumer appears; plan layout still shows a single `tower/tower.py`.
