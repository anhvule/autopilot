# 08: Live trial 2

**What to build:** One scripted scenario for each capability that merged after JAC-6 and has only run on fakes. Attended, in `cosmos-transit-backend` (plan Q20), with Roci as the owner channel (ADR 0008).

| Scenario | How it is set off | It worked when |
|---|---|---|
| CI turn | A delivered PR is made red, then made to conflict with its base | PR watch blocks the ticket and tells the owner once; the run gets a CI turn and fixes it; after two turns without green nothing more is sent |
| Run cap | A low `token_cap` on the repo while only this ticket runs, taken away after. The key holds for a whole repo, never for one ticket | Autopilot records the owner wait and tells the run to stop; nothing is closed or killed; `autopilot extend` lets it go on |
| Incident to Hotfix | `/harness:build --investigate` on ticket 07's Incident, base chosen as the deployed ref | The Diagnosis gate waits for the owner; the Reproduction fails on the deployed ref and passes on HEAD; there are two draft PRs, the Hotfix and its Forward-port; `done` refuses with only one |
| Contract-diff | A ticket that breaks the OpenAPI contract without a Declared break | The run fails at the gate; with the break declared it passes |
| Outage | While a run works, its tmux window is closed, and Linear is out of reach for one pass (a `run --once` with a wrong `LINEAR_API_KEY`; a running loop reads the key only at its start) | Autopilot's loop goes on and the other tickets are watched all the same; the owner is told once of each; Linear is read again on the next pass; the lost run goes on from its run folder after `autopilot reset`, and no run is started twice |
| Verifier | Every delivered PR above | Each has a Verification from the PR head; Run-attested Proofs are named in the PR |

Findings go under `## Live trial 2` in `live-run-findings.md`, by the same rule as trial 1.

**Blocked by:** 06 (trial 1's findings are fixed), 07 (prerequisites).

**Status:** ready-for-human

- [ ] Each of the six scenarios ran, and its row says what happened against what should have
- [ ] Every PR is still a draft; nothing was merged, deployed or sent by the harness
- [ ] `live-run-findings.md` has a row for every failure, stall and rescue, each with a priority
- [ ] The commit the trial ran from is named here, and the suite was green on macOS on it
