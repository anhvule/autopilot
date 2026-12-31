# Starting a run: route steps 1 to 3

## The contract and its Repo reality table

- If the ticket lives in Jira and has no contract file, run `autopilot ticket <ID> --contract <file>` and pass that file to `--contract`. `init` copies it into the run folder and records that path. The contract's shape is in [ticket-contract.md](ticket-contract.md).
- The contract carries a `## Repo reality` table: each type, screen or module mapped to a `file:line` on base, or `MISSING — prerequisite: <ticket>`. `init` refuses a missing table, a `file:line` that is not on base, or a MISSING row with no prerequisite, and it stops before planning. `--no-reality-check` is the owner's override: it proceeds and journals the skip. An unattended run cannot pass it. `hub reality <repo> <contract>` runs the cold reader, which prints the table; the command writes it. The checker never calls a model.

## The repo has no config the Verifier can use

- `init` starts no new run in a Solo repo whose `.harness/config.toml` is not on the remote's base, or in a Team repo with no approved config. The message names the way out, and both are the owner's: to commit and push the harness files, or to run `harness approve-config` from their own terminal. Tell them and stop. A run that has started goes on.

## Another session holds the run

- A second session's `init` exits non-zero while the holder's session is alive and its heartbeat is under 30 minutes old. The message names that holder. The holder is the parent of the one-shot shell (the shell's own pid dies with the call); a direct invoke is its own session. `CLAUDE_PID` is that session when it is set. Stop and ask the owner before `harness init <T> --take-over`; it journals the handover. An unattended run cannot pass it. A dead session, a different process start time, or a heartbeat older than 30 minutes is replaced and journaled without the flag. The holder's commands refresh the heartbeat, including while a long command is still running. `HARNESS_SESSION`, `HARNESS_API_SESSION`, or `CLAUDE_SESSION_ID` is written into `task/<T>/.lock` when one is set; none is required.

## The Lane

**Lane.** Run `harness lane <T> --touches <categories> --modules <n> --open-questions <n>`, where the categories are public-schema, migration, auth, keys, value-transfer and user-data. The script decides the lane and keeps the categories: with `migration`, one acceptance item must be tagged `migration` and prove the upgrade path. If a quick run finds more work than it planned, run `harness lane <T> --escalate "<why>"` and continue as full. The Lane only rises: a later call that would lower it is refused and changes nothing, unless the owner ran `harness owner-token <T> lane quick "<why>"`. `review record`, `review status` and `done` refuse with `no Lane decided` until this step has run.
