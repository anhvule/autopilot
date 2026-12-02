# Tower: shadow week → live Telegram sends

Tower defaults to **shadow mode**: it runs the full check-once pass and appends what it *would* have sent to `~/.harness/tower/shadow.log`, but never calls Telegram. Button taps (`poll`) stay off until live.

## Config (`~/.harness/tower/config.toml`)

| Key | Default | Meaning |
|---|---|---|
| `shadow` | `true` | Log would-sends; send nothing |
| `live_reviewed` | `false` | Set `true` only after the shadow-week + cost review |
| `chat_id` | (required) | Owner's Telegram chat |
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

   Survivors append ISO timestamps to `shadow.log`. Each Haiku Slack sort appends a `quiet_slack_check` estimate to `cost.log` (~$0.004). Each successful free-text Sonnet reply appends `reply` (~$0.05).

2. **Cost check** — after real traffic has spanned at least seven days:

   ```bash
   python3 tower/tower.py cost
   ```

   Exit 0 only when the shadow span is ≥7 days, there is at least one quiet Slack check, and unit costs match the write-up (~$0.004 / quiet check, ~$0.05 / reply). Compare the printed estimates to your Claude usage for the week.

3. **Enable live** — only after that review:

   ```toml
   shadow = false
   live_reviewed = true
   ```

   Then `tower.py run` constructs the real Telegram client, sends notices, and polls for taps. Force shadow anytime with `--shadow`.

4. **Sanity** — `tower.py check` prints the current mode (shadow / blocked-live / live) plus chat_id and token status.

## Selftest

`tower/selftest.py` keeps the live path on a fake sender (no network, no Keychain). Shadow remains the default-safe config; live is exercised only with `live_reviewed = true` and the fake.

## Write-up targets

From [2026-11-autopilot-and-tower.md](plans/2026-11-autopilot-and-tower.md) M3 Done when:

- ~$0.004 per quiet Slack check (Haiku sort)
- ~$0.05 per reply (read-only Sonnet free-text)
