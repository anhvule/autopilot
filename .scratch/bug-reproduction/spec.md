# Spec: an investigate run that Roci can start, with a control ref, a recording check and more ways to reproduce

**Status:** ready-for-agent (slice 1); the other slices need-triage

Source: the grilling in roci on 2026-12-30 about its `bug` pack (roci `.scratch/bug/spec.md`, roci ADR 0002). Vocabulary: `CONTEXT.md` (Incident, Diagnosis, Verdict, Reproduction, Probe, Culprit). Architecture: ADR 0006 (investigation inside the run), ADR 0007 (the run is not trusted with its own gates), ADR 0008 (Roci is the owner channel and calls Autopilot).

## Problem Statement

Roci's `bug` pack reviews the crashes of a release, ranks them, and writes a bug report for each one the owner keeps. It reproduces nothing itself: it asks an investigator, and for this owner that is this harness. Four things are missing for that:

- Only the owner can start an investigate run, from a terminal. Autopilot cannot, so Roci cannot.
- A Reproduction is proven against the deployed ref and the fixed tree. A bug that is in release 18 and not in 17.6 needs a third ref: one believed good, where the same check must pass before any fix exists.
- A crash reproduced on a simulator is the run's word. Nothing checks that the crash in the recording is the Incident's crash.
- When the plain steps do not reproduce, phase 0 has no ordered set of costlier means, and ends as cannot-reproduce.

## Solution

`autopilot start <T> --investigate --evidence <dir>` starts an investigate run from evidence Roci hands over (its diagnosis by reading, the crash events, a tester's issue). The run stops at the Diagnosis gate as today; `autopilot status --json` then carries the Verdict and a result file, and `autopilot answer` gives the owner's go, redirect or stop. Roci's "Fix it" is that `go`, so the cause is worked out once.

Phase 0 gains a control ref (`--good <ref>`), on which the Reproduction must pass, and names the Culprit from the diff between the two refs. On iOS a Reproduction of a crash is recorded, and a script checks the crash log against the recording and the Incident's frames. A ladder of further means runs inside the Probe cap and token budget, the costly rungs behind an owner question.

## User Stories

1. As Roci, I start an investigate run for one ticket id with a folder of evidence, and the Owner's edit still decides whether it may start.
2. As Roci, I read from `status --json` that the run waits at the Diagnosis gate, its Verdict, and the path of one result file with a fixed shape.
3. As an owner, my answer in Roci (go, redirect, stop) reaches the gate through `autopilot answer`, as for any other question.
4. As an owner, a run started this way that I stop at the gate ends with its Diagnosis and no PR, and counts as delivered with its Verdict.
5. As a prover, I prove the Reproduction against a control ref: it must fail on the deployed ref and pass on the control ref. A check that fails on both is recorded "also present", not as a failure.
6. As a run, I name the Culprit from the diff between the control ref and the deployed ref, cited to `file:line`, and may ask the owner for a bisect capped by config.
7. As an owner on iOS, a Reproduction of a crash has a recording, and a script passes it only when the crash log's time is inside the recording and the top frames of the app's own code match the Incident's.
8. As an owner, a run that crashed with other frames reports a different Incident instead of a pass.
9. As a run, when the steps do not reproduce I try the conditions of the crash events (OS version, device, low memory, orientation, locale, network off) and then sanitizers, within the caps.
10. As an owner, I am asked before test-only code is added, a repeat loop runs or a bisect starts; a Diagnosis made with test-only code says so.
11. As an owner, the result file lists what was tried when the Verdict is cannot-reproduce.
12. As an owner, what a run learnt about moving through the app is proposed as additions to a notes file of the repo, written only on my approval, and later runs read it first.

## Implementation Decisions

- **Start:** `autopilot start` gains `--investigate` and `--evidence <dir>`. The evidence is copied verbatim into the run's `inputs.md` and `evidence/`, as pasted evidence is today. `--investigate --unattended` stays refused: the run is attended through Roci, which answers the gate.
- **The interface with Roci only grows, and its version stays.** ADR 0008 asks for a new version only for a change that breaks a reader, and Roci refuses a version it does not know, so a bump would stop the home's pack. `status --json` gains, for an investigate run, `gate` (waiting or answered) and `result` (a path). The result file: `verdict`, `reproduction` (proven or not-verified), `control` (passed, failed or not-run), `suspect`, `tried`, `evidence` (paths), `notes`. Roci reads that file and nothing else of the run folder.
- **Control ref:** `prove --reproduction` gains `--good <ref>`. It runs in a throwaway worktree at that ref and stores its log as evidence of that ref, never as the run's build fingerprint (ADR 0005). The simulator pin applies; a runtime the pin does not name is not installed.
- **Recording check (iOS adapter):** a script, not the run, compares the recording's span, the crash log and the Incident's frames. Its result is a Proof the Verifier cannot replay, so it is listed as vouched by the run with the script's output attached.
- **Ladder:** rungs in order: steps, conditions, sanitizers, then test-only code, a repeat loop, a bisect. The first three count against `[investigate]` caps. The last three each need `harness wait <T> owner` with the cost named. New config, optional with defaults: `[investigate] bisect_builds = 8`.
- **Notes:** `.harness/app-notes.md`, git-ignored like the simulator pin. The run proposes a diff at the gate; only an Owner token writes it.
- **Hard limits unchanged:** no deploys, no tracker or chat writes, secrets never opened, production read only through Probes.

## Delivery slices

1. Autopilot starts an investigate run from evidence; the result file; the new `status --json` fields.
2. The control ref and the Culprit from the diff.
3. The recording check on iOS.
4. The ladder and the bisect.
5. The app notes.

## Open decisions (from ticket 01)

- **A ready bug ticket may start as an ordinary build first.** The loop picks up any ticket with the Ready marker. A marker in the ticket that says "investigate" would close this. Decided by the owner: `- kind: investigate` in the Owner's notes ([ticket 06](issues/06-investigate-marker.md)).
- **A bug ticket still needs its `## Repo reality` table.** Whoever writes the bug ticket, the home's Roci workflow included, has to give one.

## Out of Scope

- Reading a release's whole crash list, ranking, bug reports in a tracker: Roci's `bug` pack.
- A real device. Installing simulator runtimes.
- `--investigate --unattended`.

## Further Notes

- The home's Roci pack needs one workflow beside `autopilot-ticket` that starts such a run for the `bug` pack's inputs and reports the result file. That is work in the home, after slice 1.
