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

**Blocked by:** 01 (the selftest is green on macOS) and roci-owner-channel 04. Steps 4 to 8 do not have to wait for the second.

**Status:** ready-for-human

- [ ] `autopilot check` exits 0, and `autopilot.py run --once --dry-run` lists a scratch ticket made ready in Linear
- [ ] `doctor` passes on both repos, and `doctor --full` on Spendly
- [ ] roci-owner-channel 04 is done: one scratch ticket went from a Telegram message to a draft PR
- [ ] Whatever needed a manual rescue here is already a row in `live-run-findings.md`
