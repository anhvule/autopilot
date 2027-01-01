# 04: Setup for Live trial 1

**What to build:** Everything Live trial 1 needs before its first ticket is dispatched. Most of it is the owner's, because it enters keys.

Owner steps:

1. Put the Linear key in the Keychain under the service `harness-linear`. The command asks for the key, so it stays out of the shell history:
   ```bash
   security add-generic-password -a "$USER" -s harness-linear -w
   ```
   `autopilot check` neither looks for this key nor prints the command (G11, parked). The scratch tickets go in the Linear team JAC-6 came from (plan Q13).
2. Write `~/.harness/autopilot/config.toml`: `owner` (your Linear user id) and one `[repos.<name>]` for each repo, with its `path` and team, as [the autopilot skill](../../../skills/autopilot/SKILL.md) describes. It does not exist on this machine yet.
3. ~~Create a Telegram bot for Tower.~~ Not needed since 2026-12-29: Roci owns Telegram ([ADR 0008](../../../docs/adr/0008-roci-is-the-owner-channel.md)). Instead, finish [roci-owner-channel 04](../../roci-owner-channel/issues/04-roci-pack-calls-autopilot.md), whose last steps are the owner's.
4. Load the plugin from a `main` checkout that is up to date, never from a feature checkout.
5. On 2026-12-29 both target checkouts were on feature branches with uncommitted files. Commit or put that work away, and move each to its default branch.

Then, by an agent or the owner:

6. Bootstrap `cosmos-transit-backend` with `adapter = "api"` and Spendly with the iOS adapter. Set the simulator pin on this machine.
7. `doctor` passes on each repo; on Spendly, `doctor --full` prints a test count above 0.
8. `autopilot check` passes, and `autopilot.py run --once --dry-run` reads Linear without an error and starts nothing.

**Progress (2026-12-29):** steps 1 and 2 are done, and `autopilot check` exits 0.

**Jira, since 2026-12-30:** the tracker is Jira ([jira-tracker](../../jira-tracker/spec.md)), so where steps 1, 2 and 8 say Linear, read Jira. The token is in the Keychain entry `harness-jira`, and the config has `owner` (the Jira account id) and a `[jira]` table with `site` and `email`. `autopilot check` printed OK on 2026-12-30, and the login and the search ran on live Jira (jira-tracker 04). The scratch tickets are Jira subtasks.

**One sitting (owner, 2026-12-30):** the last box here, the last box of roci-owner-channel 04 and the two run boxes of [jira-tracker 04](../../jira-tracker/issues/04-first-run-from-a-jira-subtask.md) are ticked by the same run: one scratch Jira subtask, asked for in Telegram, with its ready marker written through Roci, ends in a draft PR. A marker written by another account is tried in the same sitting and must start nothing. [jira-tracker 05](../../jira-tracker/issues/05-guard-denies-atlassian-dispatch-tools.md) comes before it.

**Blocked by:** 01 (the selftest is green on macOS), roci-owner-channel 04 and jira-tracker 05. Steps 4 to 8 do not have to wait for the second.

**Status:** ready-for-human

- [ ] `autopilot check` exits 0, and `autopilot.py run --once --dry-run` lists a scratch ticket made ready in Jira
- [ ] `doctor` passes on both repos, and `doctor --full` on Spendly
- [ ] roci-owner-channel 04 is done: one scratch Jira subtask went from a Telegram message to a draft PR, with its marker written through Roci (the sitting above)
- [ ] Whatever needed a manual rescue here is already a row in `live-run-findings.md`
