# Plan: from one run to many (guardrails, Autopilot, Tower)

Source: the "Tower and Autopilot" write-up (Nov 2026), checked against harness v0.7 and [agent-harness-blueprint.md](../../agent-harness-blueprint.md) §7. Vocabulary is defined in [CONTEXT.md](../../CONTEXT.md): Autopilot, Tower, Tower rule, Owner's edit, Ready marker, Ledger, Run status.

The settled decisions come from the grilling session (Q1–Q20). Every milestone keeps the house rules: a rule that matters is a checker that exits non-zero, and every change ends with `python3 selftest.py` passing.

## Settled decisions

| # | Decision |
|---|---|
| Q1 | Four milestones: M1 guardrails, then M2 Autopilot, then M3 Tower, then M4 Slack drafts. |
| Q2 | Tower is a separate component. It carries Needs-you items to the phone and never opens a new channel. |
| Q3 | The loop code lives in this plugin. Machine config and state live in `~/.harness/`. |
| Q4 | An Owner's edit is the only build trigger, and a script checks it. |
| Q5 | One terminal interface (start · status · send · read · close), with tmux as the first backend and Herdr possible later. |
| Q6 | Codex and auto-merge chains are out of scope. Config leaves an `[ai.*]` slot open. |
| Q7 | A Ready marker in the ticket description, plus the Owner's edit check. |
| Q8 | Each repo gets a cap (iOS 1 to start), plus a global cap of 3 per machine. |
| Q9 | The ledger uses the Run status names. "Blocked" comes from the run's `waiting:` field, and the loop never writes into a run folder. |
| Q10 | A run started by hand is adopted (`adopted` in the ledger) and is never started a second time. |
| Q11 | M2 reaches the owner through a macOS notification plus `autopilot status`. Telegram arrives in M3. |
| Q12 | Cleanup after a merge is automatic. Any failure sets the run to blocked plus a notification, and nothing is ever force-deleted. |
| Q13 | Only the Autopilot writes to Linear, and only once per ticket: a status move to "started". Runs stay read-only. |
| Q14 | Tower uses a private Telegram bot. The token lives in the Keychain, and the bot answers only the owner's chat id. |
| Q15 | Tower rules are structured, live in an append-only `~/.harness/tower/rules.toml`, and are applied by a script. |
| Q16 | Free-text questions go to a read-only Sonnet agent, with a hook that refuses every write. |
| Q17 | Slack is pulled every 15 minutes and sorted by Haiku: mentions plus the configured channels only, each event checked once and kept nowhere. |
| Q18 | M3 writes nothing outward. Slack reply drafts wait for M4. |
| Q19 | Tapping new work in Slack starts a hub task. A Linear ticket only produces a notice, and builds still need an Owner's edit. |
| Q20 | Tower is its own process on the same Mac. It reads the ledger and never writes it. |

## M1: Guardrails in the existing skills (no loop yet)

Goal: everything the loop will rely on works, and is tested, from a hand-started `/harness:build`.

1. **Ready marker and Owner's edit checker.** New `skills/build/scripts/trigger.py check <T>` exits 0 only when the ticket is assigned to the owner, carries the Ready marker, and the owner made the last description edit. The marker uses the blueprint §7.1 notes block (`- agent: ready | hold | retry`, plus optional `repo:` and `mc:` lines), because that block already carries routing. Test it on recorded Linear history fixtures, never against live Linear.
2. **Run lock.** `harness init` takes a per-ticket lock (`flock` on `task/<T>/.lock`) and refuses a second live run for the same ticket. Add a selftest case for two inits racing.
3. **Machine-readable state for watchers.** `harness state <T> --json` prints status, waiting, waiting_reason, pr and done in a stable shape. The Autopilot and Tower read only this, never `state.yaml` directly.
4. **Build rule 10 wording.** Change it to: "a ticket id comes from the owner, either typed or by an Owner's edit".
5. **Guard hook.** Keep the existing draft-only rules. Add a rule that refuses `linear` and Slack write tools inside a run (build rule 9 as code).

Done when: the selftest covers 1–3, and a manual `/harness:build` on a scratch repo still passes `done`.

## M2: The Autopilot loop

Goal: tickets with an Owner's edit become draft PRs without you starting them, and merged ones get cleaned up.

Layout (inside the plugin, following blueprint §7.7 where it doesn't conflict):

```
autopilot/autopilot.py   run [--once] [--dry-run] | status | check | reset <T> | adopt <T>
autopilot/terminal.py    interface: start · status · send · read · close; backend: tmux
autopilot/selftest.py    loop logic on fakes (no Linear, no tmux, no gh)
skills/autopilot/SKILL.md   /harness:autopilot: how to start, pause, read status
~/.harness/autopilot/    config.toml · ledger.json · events.log · autopilot.lock · PAUSE
```

1. **Config** (`~/.harness/autopilot/config.toml`): interval, global cap 3, `[repos.<name>]` with the path, Linear team, prefix and cap (iOS 1), and `[ai.claude]` with pinned model and effort args. `[ai.codex]` is left as an unimplemented slot.
2. **One pass:** take the global `flock` → read the ledger → for each candidate, run `trigger.py check`, route it to a repo, check for blockers, check the caps → **claim** in the ledger (atomic `os.replace`) → dispatch. Each refusal prints `not picked up [reason]` and notifies once per distinct reason.
3. **Adoption:** if an existing `task/<T>/state.yaml`, tmux window or open PR is found, record the ticket as `adopted` and never dispatch it.
4. **Dispatch:** a tmux window named `<T> · <title words>` with an explicit cwd. Verify the cwd, start the agent, send `/harness:build <T> --unattended [--hub <slug>]`, then make the single Linear status move.
5. **Watch:** use `harness state <T> --json` together with `terminal.status`. Waiting means blocked, with one notification per episode. If there's no state after the grace period, notify once. An agent that disappears before its PR becomes `lost`.
6. **Delivered → cleanup:** when `gh` shows the PR merged and the agent is idle, send `/harness:build-cleanup <T>`, wait for it to exit 0, then close the window and mark the run cleaned. Any failure marks it blocked, and nothing is ever force-deleted.
7. **Notify:** `osascript` notifications, plus an append to `events.log`. `autopilot status` prints the departures board (ticket · repo · AI · status).
8. **Questions without the owner:** blueprint §7.5 coordinators (`/harness:hub clarify <slug> --autopilot`) for runs linked to a hub. This is optional in M2. Ship it once one hub-linked run has parked a question.

Done when: `autopilot/selftest.py` covers claim, adopt, caps, each refusal reason and each Run status transition on fakes, and a `--once` pass on one real scratch ticket goes all the way from the Ready marker to a draft PR to cleaned.

**tmux env work feeds this milestone.** Finish the [tmux test guide](../tmux-agent-environment-test-guide.md) scenarios first. Their pass criteria (no `kill`/`lsof`, `send-keys` hitting the right pane) are the same ones `terminal.py` needs. The guide and `templates/dev-env.sh` are still uncommitted.

## M3: Tower

Goal: everything that needs you reaches your phone, and nothing else does.

```
tower/tower.py      run | check | cost | rules
tower/selftest.py   rule filter, dedupe and routing on fakes
~/.harness/tower/   config.toml · rules.toml (append-only) · seen.log · shadow.log · cost.log
```

1. **Bot:** a private Telegram bot. The token comes from the Keychain (`security find-generic-password`), and messages from any other chat id are dropped.
2. **Sources and the check-once pass:** the Autopilot's ledger (read-only), clarify files, `gh`, Linear and Slack. Each event goes through the Tower rules (script) → a check against the real state → send or drop. No inbox.
3. **Messages:**
   - questions as buttons, with replies written back through `harness clarify ... answer`
   - PR ready (title, the Needs-you items from the handoff, link)
   - new work
   - free text
   - proposed rules
4. **Slack:** pulled every 15 minutes, with Haiku sorting into "my work" or silent. Only mentions and configured channels are watched.
5. **Free text:** a Sonnet agent with read-only tools. A `tower` guard hook refuses every write and every outbound action.
6. **Rules:** Tower proposes a rule → you tap Add → it's appended to `rules.toml`. Removing a rule is a new line that cancels it, so nothing is ever edited in place.
7. **New work:** a Slack thread gets a "Run" button that starts a hub task. A Linear ticket gets a notice only.

Done when: the selftest covers the rule filter, dedupe across restarts and the chat-id guard. Then run a week in shadow mode, logging what it *would* have sent, before turning on real sends. Compare the cost against the write-up's numbers (~$0.004 per quiet Slack check, ~$0.05 per reply).

**Shadow → live (ops):** `shadow = true` is the default. Run `tower.py run` for ≥1 week; survivors append to `~/.harness/tower/shadow.log`, and Haiku/Sonnet paths append kind-separated estimates to `cost.log` (`quiet_slack_check` / `slack_draft` / Sonnet `reply`). Review with `tower.py cost` (exit 0 when the span is a full week, quiet checks are logged, and drafts are not billed as Sonnet reply); compare printed totals to Claude usage. Then set both `shadow = false` and `live_reviewed = true` in `~/.harness/tower/config.toml`. Live sends are refused unless that review stamp is present. See [docs/tower-shadow-and-live.md](../tower-shadow-and-live.md).

## M4: Slack reply drafts

Tower shows a drafted reply with Send / Don't send buttons. Only your tap sends it. This is the first outward write, so it needs its own guard hook rule, a selftest proving nothing sends without a tap, and an ADR (it's hard to reverse and surprising to anyone who knows the earlier "Tower writes nowhere" rule).

## Still out of scope

Codex adapters, auto-merge chains (blueprint §7.6), simulator slot pool, Herdr backend, hub-level retro. Revisit after M2's scorecards: if runs grade A/B at a cap of 1, raise the iOS cap before adding anything new.
