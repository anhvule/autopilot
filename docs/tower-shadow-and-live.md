# Tower: shadow week → live Telegram sends

Tower defaults to **shadow mode**: it runs the full check-once pass and appends what it *would* have sent to `~/.harness/tower/shadow.log`, but never calls Telegram. Button taps (`poll`) stay off until live.

## Config (`~/.harness/tower/config.toml`)

| Key | Default | Meaning |
|---|---|---|
| `shadow` | `true` | Log would-sends; send nothing |
| `live_reviewed` | `false` | Set `true` only after the shadow-week + cost review |
| `chat_id` | (required) | Owner's private chat with the bot. In a group, notices go out and taps do nothing |
| `slack_channels` / `slack_interval` | `[]` / `900` | Slack pull allowlist and cadence |
| `hub_root` / `clarify_globs` | | Clarify answers and Slack Run → hub task |

Live Telegram requires **both** `shadow = false` and `live_reviewed = true`. Setting only `shadow = false` is refused: `tower.py run` exits 1 and prints the gate message.

## Procedure

1. **Shadow week** — keep `shadow = true` (default). Run:

   ```bash
   python3 tower/tower.py run
   # or one pass:
   python3 tower/tower.py run --once
   ```

   Survivors append ISO timestamps to `shadow.log`. `cost.log` lines are kind-separated:

   | kind | path | write-up rate |
   |---|---|---|
   | `quiet_slack_check` | Haiku my_work/silent sort | ~$0.004 |
   | `slack_draft` | Haiku Slack reply draft | ~$0.004 |
   | `reply` | Sonnet free-text only | ~$0.05 |

   Haiku drafts are **not** billed as Sonnet `reply`.

2. **Cost check** — after real traffic has spanned at least seven days:

   ```bash
   python3 tower/tower.py cost
   ```

   Exit 0 when the shadow span is ≥7 days, at least one quiet Slack check is logged, and
   `reply` lines (if any) are Sonnet-scale — not Haiku draft rates mislabeled as reply.
   The command prints logged totals next to the write-up budget; **compare both to your
   Claude usage for the week** (the gate is not a constants==constants proof).

3. **Enable live** — only after that review:

   ```toml
   shadow = false
   live_reviewed = true
   ```

   Then `tower.py run` constructs the real Telegram client, sends notices, and polls for taps. Force shadow anytime with `--shadow`.

4. **Sanity** — `tower.py check` prints the current mode (shadow / blocked-live / live) plus chat_id and token status.

## Taps

- **One Tower.** `tower.py run` holds `~/.harness/tower/tower.lock`. A second one exits 2, a shadow one included.
- **Only you.** A tap or a question counts only when you sent it, in your private chat with the bot. There `chat_id` is also your user id. In a group it is not, so nothing counts, and `tower.py check` says so.
- **Once.** Tower saves its place in Telegram's stream (`updates.json`) before it handles each tap, so a restart never repeats one. If it stopped in the middle of a tap, it tells you, and you tap again.
- **Made while Tower was off.** Telegram keeps taps for a day. After a restart every one counts, except Send: Tower posts nothing and asks you to tap Send again. A gap of 15 minutes between polls, such as a sleeping Mac, counts as off too. With `run --once` every tap is made while Tower is off, so Send needs the running loop.
- **A Send in doubt.** After a crash or a timeout in the middle of a post, Slack may or may not have it. Tower asks, with **Send again** and **Drop**, and posts nothing until you tap. When Slack plainly refused, the draft stays and Send works again.

If you give Tower another bot, delete `updates.json`: the new bot counts its updates from another number.

## Selftest

`tower/selftest.py` keeps the live path on a fake sender (no network, no Keychain). Shadow remains the default-safe config; live is exercised only with `live_reviewed = true` and the fake.

## Write-up targets

From [2026-11-autopilot-and-tower.md](plans/2026-11-autopilot-and-tower.md) M3 Done when:

- ~$0.004 per quiet Slack check (Haiku sort)
- ~$0.004 per Slack reply draft (Haiku; separate from Sonnet)
- ~$0.05 per reply (read-only Sonnet free-text)

M4 Send-gated Slack post: [ADR 0003](adr/0003-tower-first-outward-slack-write.md).
