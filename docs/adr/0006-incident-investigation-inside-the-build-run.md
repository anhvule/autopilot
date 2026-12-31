# Incident investigation runs inside the build run, not the hub

roci splits a bug in two: a hub task investigates and writes ticket contracts, the owner taps to create the tickets, and then a separate build runs for each one. This harness already has a hub `investigate` task kind, and the glossary says the hub "never builds tickets" and a run is "on one ticket". Even so, `/harness:build --investigate` puts the investigation inside the run as phase 0. Its Diagnosis writes the ticket contract, an owner gate follows, and the same run then fixes the Incident. A future reader comparing this with roci or with the hub will wonder why, so the choice is recorded here.

## Decision

- `build --investigate <T>` or `--investigate --adhoc <slug>` starts a run from an Incident. Phase 0 produces a Diagnosis with one Verdict and a ticket contract in the run folder.
- The plan-reviewer reads the Diagnosis cold, then the run waits on the owner (go, redirect or stop). `--investigate --unattended` is refused in v1.
- After go, the run continues as an ordinary full-lane run on that contract.
- A cause outside this repo, or one that needs several tickets, ends the run with Verdict `elsewhere`. The run never hands off to the hub and never makes a partial fix.
- A Hotfix base gives the run a second draft PR, the Forward-port, which `done` requires.

## The Forward-port is settled, not always made (2027-01-01)

`done` required the second PR even when main never had the code. In live trial 1 (row 13) the cherry-pick conflicted because main has no such file, and the only way on was an empty commit by hand and an empty PR.

A Hotfix is not delivered until its Forward-port is settled: a second pull request, or the owner's recorded choice that there is nothing to port. When the cherry-pick conflicts, or main has none of the files the Hotfix changed, the run waits on the owner with both choices. "Nothing to port" is recorded with their words, the Hotfix's PR body and the handoff say it, and the Reproduction is recorded as not applicable to main. "Bring it" is the path as it was: the owner resolves the conflict by hand, and a second PR follows.

The choice takes an Owner token (ADR 0007), from the owner's terminal or through `autopilot answer`, also in a run the owner drives. A run that could say "nothing to port" by itself would have a way around this gate.

## Considered options

- roci's shape, hub investigate → tickets → builds: rejected for v1. It makes a one-repo production fix take two commands and a tracker write, and most Incidents are one repo, one cause.
- Both, with phase 0 handing cross-repo causes to the hub: rejected to keep one path. `elsewhere` plus a draft contract gives the owner the same next step without coupling the run to the hub.
