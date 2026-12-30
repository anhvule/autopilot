# Roci is the owner channel, and it calls Autopilot

**Status:** accepted (owner, 2026-12-29)

Roci is the owner's orchestrator. It lives in its own repo, turns what the owner says into work, and already owns their Telegram bot. Tower was built as this harness's own phone channel and has never run live. The two cannot share a bot: Telegram gives each message and each tap to one reader, so each would lose what the other took. That is how this came up, on 2026-12-29, while Tower was being set up with Roci's bot.

Roci's `harness` pack also starts `/harness:build` by itself. It calls the goal done when the run says `harness done` exited 0. By ADR 0007 that is only a claim. That path has no Verification, no PR watch and no run cap.

## Decision

- **Roci is the only program that talks to the owner on Telegram.** It asks, tells and takes the answers. The harness gets no bot of its own.
- **Roci calls Autopilot, never `/harness:build`.** Autopilot stays the one that starts runs, watches them, runs the Verifier, watches the PR and keeps the caps. Roci holds no copy of those rules.
- **Three commands are the whole interface:** `autopilot start` asks for one ticket, `autopilot status --json` says where every ticket stands, and `autopilot answer` gives the owner's answer to an open question. Roci reads no ledger and no run folder, so those stay free to change.
- **Roci says a ticket is delivered only when Autopilot does,** which is after a passing Verification.
- **An answer in Roci counts as the owner's.** `autopilot answer` mints an Owner token for the question that was asked and applies it at once, exactly as a Tower tap does. This adds a source of Owner tokens to the two in ADR 0007.
- **The Owner's edit still decides what may start.** `autopilot start` skips the wait for the next look at Linear. It skips none of the checks.
- **Tower does not run on a machine where Roci is the owner channel.** Its code stays. Whether its Slack and Linear notices move to Roci is a later decision (tower-m3-m4 05).

## Consequences

- Live trial 1 tries Roci with Autopilot, not Tower in shadow, so it waits for the tickets in `.scratch/roci-owner-channel/`.
- Any program running as the owner can call `autopilot answer`, a run included. The guard denies it in a run's session, as it does the other owner verbs. As ADR 0007 says, that stops a fallible run and is not the security boundary: the Verifier is.
- The two repos meet at a versioned JSON answer. A change that breaks it needs a new version number, and Roci refuses a version it does not know.
- When Roci is down, runs go on and nothing is lost. Autopilot still shows its macOS notifications, and the owner can answer from a terminal.

## Considered options

- **A second bot for Tower.** Works today with no code. Rejected: the owner would have two chats that ask about the same work, and Roci would still not know what happened to a build.
- **Keep Roci's direct build and add the Verifier to it.** Less to change in the harness. Rejected: Roci would have to grow its own PR watch, caps and recovery, and the two copies would drift apart.
- **Let Roci read the ledger and mint tokens itself.** Rejected: it ties Roci to files whose shape changes with most Autopilot tickets.
