# Spec: `/harness:build --investigate`, from production Incident to Hotfix

**Status:** ready-for-agent

Source: the grilling on 2026-12-07 (Q1–Q20), which drew on roci's `bug` workflow (hub investigate → `check` gate → owner tap → build fanout, described in roci `README-dev.md`). Vocabulary: `CONTEXT.md` (Incident, Diagnosis, Verdict, Reproduction, Hotfix, Forward-port, Probe, Escape). Architecture: ADR 0001 (shared core + stack adapter), ADR 0002 (goal-first runs), **ADR 0006 (investigation runs inside the build run)**.

Deliver in the slice order below. Each slice ends with `python3 selftest.py` green. Don't open the next slice until the previous slice's done-when lines pass.

## Problem Statement

The harness turns a ticket into a proven draft PR, but it has no path from a production symptom to a fix. `build --fix` only handles problems the owner reports on a run's own PR. The hub's `investigate` task reads but never fixes. Nothing records which deployed build was broken, proves that a test captures the Incident, lands a fix on the deployed ref, or carries it back to main. When a production Incident is caused by a PR the harness delivered, the retro never hears about it.

## Solution

`/harness:build --investigate <T>` (or `--investigate --adhoc <slug>`) starts a run from an Incident. **Phase 0** gathers evidence (pasted by the owner, or captured by read-only Probes), and writes a Diagnosis with exactly one Verdict plus a ticket contract in the run folder. The plan-reviewer reads the Diagnosis cold, then the run waits on the owner: go, redirect or stop. After go, the run continues as an ordinary **full-lane** run on that contract. The Reproduction must fail on the deployed ref and pass on HEAD. When the fix is a Hotfix, the run opens a second draft PR, the Forward-port, onto main. Runs with Verdicts other than `fix` end with a handoff and no PR. A culprit PR from an earlier harness run is recorded as an Escape against that run.

## User Stories

1. As an owner, I want to start a run from an Incident with `build --investigate <T>`, so that a production symptom gets the same proof and review bar as a ticket.
2. As an owner without a tracker ticket, I want `--investigate --adhoc <slug>`, so that the rule that ticket ids come from the owner still holds.
3. As an owner, I want the Incident text and pasted evidence saved verbatim to `inputs.md`, so that the Diagnosis cites what I actually reported.
4. As a run, I want phase 0 to produce `task/<T>/diagnosis.md` with cause, cited evidence, Reproduction, deployed sha and one Verdict, so that the gate has one artifact to judge.
5. As a run, I want phase 0 to write the ticket contract from the Diagnosis, so that the rest of the run is an ordinary run on that contract.
6. As an owner, I want the plan-reviewer to read the Diagnosis cold before I see it, so that a weak diagnosis is caught before it reaches me.
7. As an owner, I want the run to stop at a gate (`harness wait <T> owner`) with go / redirect / stop, so that no production fix starts without my yes.
8. As an owner, I want `--investigate --unattended` refused in v1, so that unattended production fixes don't exist yet.
9. As an owner, I want every investigate run forced into the full lane, so that an Incident fix gets plan, code and fresh-eyes review whatever its size.
10. As an owner, I want Verdict `elsewhere` (cause in another repo, or several tickets needed) to end the run with a draft contract for that repo, so that I never get a partial fix.
11. As an owner, I want Verdict `not-code` to end with a handoff listing my steps (config, infra, data, third party) and no PR.
12. As an owner, I want Verdict `cannot-reproduce` to stop at the gate, where I can still approve a fix whose Reproduction is recorded `not-verified` and disclosed.
13. As an owner, I want a revert of the culprit PR accepted as a `fix`, under the same Reproduction rule.
14. As a prover, I want a Reproduction proven only when it fails on the deployed ref and passes on HEAD, so that a test that always passes can't claim to capture the Incident.
15. As a run, I want the deployed ref from `[release] deployed_ref_cmd`, `--deployed <ref>` as an override, and a blocking question when neither gives one.
16. As an owner, I want Probes declared in `[probes]` and called only via `harness probe <T> <name> "<query>"`, so that every production read is journaled and keys never reach the model.
17. As an owner, I want Probe output scrubbed and stored under `task/<T>/evidence/`, and the PR body and handoff to describe evidence without pasting raw production payloads.
18. As an owner, I want phase 0 capped by `[investigate] max_probes` and a token budget, ending as `cannot-reproduce` with the Diagnosis so far when it hits the cap, and the cap reported to me.
19. As an owner, I want the Diagnosis to pick main or the deployed ref as base (main when main still has the bug and the next release is soon enough), confirmed at the gate.
20. As a run, I want a Hotfix cut as `hotfix/<T>` from the deployed ref and opened as a draft PR against `[release] branch_template`, with a blocking question when that branch doesn't exist and never a remote branch created.
21. As an owner, I want the same run to make the Forward-port: a second worktree on main, a cherry-pick, the Reproduction proven again there, and a second draft PR.
22. As a done checker, I want `done` to fail a Hotfix with no Forward-port PR and passing Forward-port Reproduction.
23. As a done checker, I want `done` to exit 0 for `not-code`, `cannot-reproduce` and `elsewhere` once the Diagnosis, handoff and my gate acknowledgement exist.
24. As Autopilot status, I want non-fix Verdicts shown as delivered with their Verdict, not failed.
25. As a retro, I want a culprit PR from a harness run recorded as `harness owner <culprit-T> fix "<Incident>" --layer <…>`, so that the Escape lands on the culprit's scorecard.
26. As `harness-init`, I want to offer `[release]` and `[probes]` setup once, optional for solo repos, with stack adapters suggesting probe defaults (crash reports for iOS, logs for API).

## Implementation Decisions

- **Shape (ADR 0006):** investigation is phase 0 of a build run, not a hub task. No handoff to the hub. Phase 0 writes `diagnosis.md` + the contract, then `harness lane` is forced to full.
- **New run state:** `kind = "investigate"` in `state.yaml`, plus `verdict`, `deployed_sha`, `base_kind = main|hotfix`, and `forward_port` (worktree, branch, PR) when it's a Hotfix. Old run folders without these fields keep loading.
- **Gate:** the plan-reviewer's findings on the Diagnosis are recorded like any review. Then `harness wait <T> owner "diagnosis"`. The owner's answer is recorded with `harness owner <T>`, so redirects count on the scorecard.
- **Verdict checker:** `harness diagnosis <T> check` refuses a Diagnosis without exactly one Verdict, without a deployed sha (unless the Verdict is `not-code`), or with uncited claims, meaning citations to evidence files or `file:line`.
- **Reproduction proof:** a new prove mode, `harness prove <T> A<n> --method <m> --reproduction --cmd "<cmd>"`. It runs the command in a scratch worktree at the deployed ref (it must fail) and at HEAD (it must pass), and stores both logs. It reuses the existing `--baseline` machinery for running on another ref. If no failure is seen on the deployed ref, the result is `not-verified`.
- **Config, all optional with safe defaults (compatibility rule):** `[release] deployed_ref_cmd = ""`, `branch_template = ""`. `[probes] <name> = "<cmd with {query}>"`. `[investigate] max_probes = 15`, `token_budget = 150000`.
- **Probes:** `harness probe` runs the command with no secrets in argv, scrubs stdout (reusing the run's scrub), writes `evidence/<n>-<name>.txt`, journals the call and counts it against the budget. Raw `curl` and other production access in phase 0 are blocked by the existing guard rules (no remote writes; production reads only through probes).
- **Hotfix delivery:** `harness pr` gains `--forward-port`, which opens the second draft PR from the forward-port worktree. Both PRs stay drafts, and readying, merging and deploying stay with the owner.
- **Escape link:** when `diagnosis.md` names a culprit PR that maps to a harness run (by branch prefix or ledger), phase 0's gate step records the owner fix event against that run. This works after cleanup, as `harness owner` already does.
- **Hard limits unchanged:** no deploys, no remote migrations, no tracker or chat writes, no release-branch creation, secrets never opened.

## Delivery slices

1. **Phase 0 core:** `--investigate` flag and refusal with `--unattended`; `kind = investigate`; `diagnosis.md` + `diagnosis check`; cold-read gate + owner wait; forced full lane; non-fix Verdicts end through `done` without a PR; Autopilot status shows the Verdict. Revert allowed as a fix. Base is main only in this slice.
   *Done when:* selftests show a fake Incident run reaching the gate, `go` continuing into the normal route, and each non-fix Verdict ending with `done` exit 0 and no PR.
2. **Reproduction + deployed ref:** `[release] deployed_ref_cmd`, `--deployed`, blocking question fallback; `prove --reproduction` red-on-deployed / green-on-HEAD.
   *Done when:* a Reproduction that passes on the deployed ref is `not-verified`, and one that fails there and passes on HEAD is a pass with both logs.
3. **Probes + budget:** `[probes]`, `harness probe`, scrub, evidence folder, journal, caps; `harness-init` offer and adapter defaults.
   *Done when:* a fake probe's secret-shaped output is redacted on disk, the cap ends the run as `cannot-reproduce`, and the guard refuses a raw production call in phase 0.
4. **Hotfix + Forward-port:** base choice at the gate, `hotfix/<T>` from the deployed ref, `branch_template` + blocking question, forward-port worktree, cherry-pick, re-proven Reproduction, `pr --forward-port`, `done` requiring both.
   *Done when:* `done` fails a Hotfix without its Forward-port and passes with both draft PRs (via a fake `gh`) and both Reproductions proven.
5. **Escape link:** culprit PR → `harness owner <culprit-T> fix`.
   *Done when:* the culprit run's scorecard shows the fix event, and the next `retro` lists it as an Escape.

## Testing Decisions

- Test external behavior only: CLI exit codes, PASS/FAIL lines, `state.yaml` fields, files in the run folder. Fake `gh`, fake probes and a throwaway git repo with a tagged "deployed" commit carrying the bug.
- Prior art: `tests/test_adapter.py` (prove, known-red, `--baseline`), the existing `--fix` and `owner` event tests, and the API adapter's redaction tests (ticket 04).
- `python3 selftest.py` green after each slice.

## Out of Scope

- Automatic intake: Autopilot picking up Incident tickets, or watchers on Sentry, Slack or alerts (Q5; next step once the attended flow has been used a few times).
- `--investigate --unattended`.
- Handing investigation to the hub, and multi-repo or multi-ticket fixes (Verdict `elsewhere` instead).
- Production DB queries, deploys, rollbacks, creating release branches, tracker writes.
- Changing roci; its dev pack can call `build --investigate` later as its own work.

## Further Notes

- roci's private dev pack (with the `bug` workflow's kickoff text) was not in `roci-main`, so this spec draws only on the README-dev description of that workflow.
- `--base` appears in `api-harness-deep-dive.md` but `harness.py` has no such flag. Slice 4 is the first real base override.
- Tracker note: local markdown under `.scratch/incident-investigation/`, following the deferred-capabilities convention.
- ADR 0005 binds proofs to a build fingerprint instead of HEAD. The Reproduction's deployed-ref half runs on another tree, so it must be stored as evidence of that ref and must not count as the run's own build fingerprint.
