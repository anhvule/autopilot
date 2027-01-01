# 04: Roci's harness pack calls Autopilot

**What to build:** The `harness` pack in the owner's Roci home (`packs/harness`) asks Autopilot for a build and follows it, in place of starting `/harness:build` itself. See ADR 0008. The pack is outside this repo; read the home's `CLAUDE.md` first, and do not touch `core/`.

- **Start:** a `harness-build` goal runs `autopilot start <T>`. Exit 0 means asked for, or that Autopilot has it already. Exit 1 is a refusal: it reaches the owner with its reason, and the goal is parked. A request that waits is under `requests` in `status --json`, with `waits_for`. One that a pass then refuses is under `refusals`, with the reason. Asking again does not make it start sooner.
- **Follow:** a trigger reads `autopilot status --json` and turns each change into one event with a key that never repeats, so a restart sends nothing twice. A `version` it does not know is an error the owner sees.
- **Ask:** a blocked ticket with a `question` becomes a Roci question with that button. The tap runs `autopilot answer <T> --question <mark> --via roci`, from Roci's own process: under an agent session, with `CLAUDECODE` or the like set, it is refused. Exit 3 means too late, and the owner is told so. Exit 1 is told with its reason. A blocked ticket with no `question` is a message with the reason and the terminal command.
- **End:** `delivered` ends the goal with the PR, and the Verdict when there is one (only an investigation has one). `failed` and `lost` park it with the reason.
- **A PR that goes red or conflicts after delivery** is told too, though its goal has ended.
- **A ticket Autopilot picked up from Linear by itself** gets a goal of its own, so it reaches the owner in the same way.
- **The direct build workers go.** `build-spendly` and `build-autopilot-test` are replaced. `build-cairn` stays as it is: it builds from GitHub issues, which Autopilot cannot read. Its builds still have no Verification.
- Spendly and `cosmos-transit-backend` work because they are in Autopilot's config. The pack keeps no list of repos.

**First, once on live Linear, with the owner's OK:** `autopilot start` with an id that does not exist must say `[no-such-ticket]`, and with a real ticket that is not ready it must give the right reason. Neither starts anything. The query has only been tried on a stand-in so far, and the words Linear uses for an unknown id are from memory.

**The owner's steps, after review:** the pack has been paused on purpose, because resuming it starts its unfinished builds again. Drop those builds first. Then resume the pack and restart Roci, each with the home's own commands. No agent does any of this without being asked.

**Blocked by:** 01, 02, 03.

**Status:** ready-for-human (built, reviewed and in the Roci home since 2026-12-30, with the pack still paused; the last box is the owner's)

- [x] `autopilot start` was tried on live Linear with an unknown id and with a ticket that is not ready
- [x] The pack's simulator tests cover: started, refused, blocked and answered by a tap, answered too late, blocked with no button, delivered, failed, and red after delivery
- [x] A restart in the middle of each of those sends nothing twice
- [x] A ticket that was picked up from Linear without Roci still reaches the owner
- [x] No worker in the pack starts `/harness:build`, apart from `build-cairn`, which is unchanged
- [x] Nothing in the pack reads Autopilot's ledger or a run folder
- [x] `roci test` passes for the pack
- [ ] Owner: the old builds are dropped, the pack is resumed, and one scratch ticket went from a Telegram message to a draft PR (a Jira subtask, in the one sitting of live-proving 04)

## Where it is

- The pack is `packs/harness` in the Roci home. That home is no git repo, so there is no PR. The old pack is in `harness.prev/` beside it.
- **The owner's steps**, how it works and its known limits: `packs/harness/NOTES.md` there. The restart comes before the resume, so the old pack never runs unpaused.
- The core that ran on 2026-12-30 was started from an agent session. `autopilot answer` refuses under that, and a plain restart keeps it. The steps clear it first.
- It needs the checkout at `~/Documents/autopilot` to have `status --json`, `start` and `answer`, so 01 to 03 have to be merged and pulled first.
- Not tried: real Telegram, and a real build from a message to a draft PR. That is the last box.
