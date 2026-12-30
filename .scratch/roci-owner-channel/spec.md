# Spec: Roci is the owner channel

**Status:** ready-for-agent

The decision and why: [ADR 0008](../../docs/adr/0008-roci-is-the-owner-channel.md). Vocabulary: [CONTEXT.md](../../CONTEXT.md). Read [ADR 0007](../../docs/adr/0007-the-run-is-not-trusted-with-its-own-gates.md) too.

## Problem

The owner works through Roci, on Telegram. Roci starts builds by itself today, so they skip the Verifier, the PR watch and the run caps. When a run waits on the owner, an answer given in Roci cannot end that wait, because no Owner token is made. Tower could do that, but it needs the bot Roci already uses.

## Solution

Autopilot gets three commands that a program can use: `start`, `status --json` and `answer`. Roci's `harness` pack uses those and stops calling `/harness:build`.

| # | Ticket | Repo | Blocked by |
|---|---|---|---|
| 01 | [`autopilot status --json`](issues/01-autopilot-status-json.md) | autopilot | none |
| 02 | [`autopilot answer`](issues/02-autopilot-answer.md) | autopilot | 01 |
| 03 | [`autopilot start`](issues/03-autopilot-start.md) | autopilot | 01 |
| 04 | [Roci's harness pack calls Autopilot](issues/04-roci-pack-calls-autopilot.md) | the Roci home | 01, 02, 03 |
| 05 | [`harness wait <T> clear` settles one question](issues/05-wait-clear-settles-one-question.md) | autopilot | 02 |
| 06 | [`go` and `redirect` end only the wait they answer](issues/06-go-and-redirect-settle-one-question.md) | autopilot | 05 |

02 and 03 can be built at the same time, but both add a command in `autopilot/autopilot.py`, so the second to land merges the first.

## User stories

1. As the owner, I want to ask Roci for a ticket to be built, so that I do not have to wait for the next look at Linear.
2. As the owner, I want to hear at once why a ticket will not start.
3. As the owner, I want one Telegram message when a run needs me, with a button when one tap can answer it.
4. As the owner, I want my tap to end the wait, so that the run goes on without a terminal.
5. As the owner, I want a tap on an old question to change nothing.
6. As the owner, I want Roci to call a ticket delivered only after a passing Verification.
7. As the owner, I want a ticket Autopilot picked up from Linear by itself to reach me through Roci too.
8. As the owner, I want a run to be unable to answer its own question by calling the new command.
9. As the owner, I want nothing lost or sent twice when Roci or Autopilot restarts.

## Out of scope

- Tower's Slack and Linear notices, Slack reply drafts and clarify questions from the Hub. That is [tower-m3-m4 05](../tower-m3-m4/issues/05-tower-shadow-week-then-live-sends.md).
- Removing Tower's code.
- Answers in the owner's own words: the diagnosis gate, a device result, a Waiver. Roci shows the terminal command for those, as a Tower notice has no button for them either.
- Marking a PR ready, merging or deploying.
- Changes to Roci's core. Only its `harness` pack changes.

## Testing

Each harness ticket ends with a green `python3 selftest.py`, on fakes. The Roci pack has its own simulator tests. The whole chain is first tried live in Live trial 1.
