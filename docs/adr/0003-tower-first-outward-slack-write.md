# Tower's first outward write: Slack reply only after Send

M3's rule was that Tower writes nowhere outward (Q18): it carries Needs-you items and notices to the owner's phone, and Slack reply drafts waited for M4. M4 now lets Tower show a drafted Slack reply with Send / Don't send. Only an owner Send tap posts to Slack; Don't send drops the draft. That is the first outward write, and it is hard to reverse — anyone who learned "Tower writes nowhere" will be surprised — so the break is recorded here.

## Decision

- Tower may post to Slack **only** through the owner Send tap path (`send|<draft-id>` → `Slack.post`).
- Draft generation and the Telegram notice never post. Don't send drops the draft and posts nothing.
- `Slack.post` itself refuses unless the Send gate is armed (`.tower-slack-send` under the Tower sessions dir, or `HARNESS_TOWER_SLACK_SEND=1`). A guard hook applies the same gate to Slack write tools in a Tower session.
- One tap posts once. The draft is marked before the post and kept after it, so a repeated tap posts nothing. When Tower cannot know whether Slack got a post (a crash or a timeout), it asks the owner and never tries again by itself (owner, 2026-12-27).
- A Send tapped while Tower was off posts nothing: the thread may have moved on, so Tower asks for the tap again (owner, 2026-12-27).
- Selftests prove nothing sends without a Send tap.

## Considered options

- Keep writing nowhere forever: rejected; the owner still needs a phone-approved Slack reply without opening Slack.
- Auto-send drafts after a timeout: rejected; the whole point of M4 is an explicit tap.
- Allow free-text Sonnet to post: rejected; Q16 keeps that agent read-only; Send is a separate, narrower gate.
