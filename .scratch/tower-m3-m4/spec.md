# Spec: Tower M3 remainder + M4 Slack reply drafts

Source plan: `docs/plans/2026-11-autopilot-and-tower.md` (settled decisions Q1–Q20; milestones M3 remaining work and M4).

## Already shipped (out of scope for these tickets)

M1 guardrails, M2 Autopilot loop, and the M3 core (Tower rules, dedupe, chat-id guard, shadow mode, clarify buttons, mute-rule taps, ledger Needs-you / PR-ready notices).

## Remaining behaviour

- Slack is pulled on a cadence, sorted by Haiku into “my work” or silent, checked once and kept nowhere.
- Free-text from the owner’s Telegram chat is answered by a read-only Sonnet agent; a Tower guard refuses every write and outbound action.
- New work: Slack gets a Run button that starts a hub task; Linear produces a notice only (builds still need an Owner’s edit).
- PR-ready notices include title, handoff verdict, and link.
- After a shadow week and cost check, live Telegram sends turn on.
- M4: drafted Slack replies with Send / Don’t send; only a tap sends; ADR records the first outward write.

Vocabulary: `CONTEXT.md` (Tower, Tower rule, Autopilot, Ledger, Owner’s edit, Ready marker, Hub, Clarify file, Needs you, Handoff).

## Tickets

See `.scratch/tower-m3-m4/issues/`.