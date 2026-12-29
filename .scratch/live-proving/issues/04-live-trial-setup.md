# 04: Setup for Live trial 1

**What to build:** Everything Live trial 1 needs before its first ticket is dispatched. Most of it is the owner's, because it enters keys.

Owner steps:

1. Put the Linear key in the Keychain, with the command `autopilot check` prints. The scratch tickets go in the Linear team JAC-6 came from (plan Q13).
2. Create the Telegram bot if there is none, put its token in the Keychain, and write `chat_id` in `~/.harness/tower/config.toml`. Leave `shadow = true` and `live_reviewed = false`.
3. Load the plugin from a `main` checkout that is up to date, never from a feature checkout.

Then, by an agent or the owner:

4. Bootstrap `cosmos-transit-backend` with `adapter = "api"` and Spendly with the iOS adapter. Set the simulator pin on this machine.
5. `doctor` passes on each repo; on Spendly, `doctor --full` prints a test count above 0.
6. `autopilot check` passes.

`~/.harness/` held only a `backups` folder on 2026-12-29: Tower has never run on this machine. That is why tower-m3-m4 05 is open again.

**Blocked by:** 01 (the selftest is green on macOS).

**Status:** ready-for-human

- [ ] `autopilot check` exits 0
- [ ] `doctor` passes on both repos, and `doctor --full` on Spendly
- [ ] `python3 tower/tower.py run --once` writes to `~/.harness/tower/shadow.log` and sends nothing
- [ ] Whatever needed a manual rescue here is already a row in `live-run-findings.md`
