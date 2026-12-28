---
name: retro
description: Turn repeat misses into code — read the scorecards since the last retro, trace each escape to the layer that missed it, and fix it code-first with no net prose growth. Usage — /harness:retro (from the repo's main checkout; due every 5 finished runs)
disable-model-invocation: true
---

# Retro

**Goal:** every escape since the last retro has a fix one rung up the ladder from where it slipped, or a recorded reason why not, and `harness retro record` accepts the result.

`harness` means `python3 "<base directory of the build skill>/scripts/harness.py"`. The build skill sits next to this one, at `../build`.

## Steps

1. **Measure first.** Run `harness retro size` and keep the byte count. When the repo is linked to a hub, `retro size` also takes the before snapshot in the hub. Then run `harness retro status` and `harness scoreboard --since-retro`. Compare runs only within one version; a version line with `unknown` data is unknown, not zero.
2. **Start from escapes.** For each `ESCAPE` line, read that run's folder (`task/<T>/` or `task/_archive/<T>/`): its journal, reviews, verify index and handoff. Name **the layer that missed it** and the concrete signal it would have needed. An `OVERSTATED` line is a result the run called passed and the Verifier found false: read `problems` in that Verification, and ask why the run believed it. Then scan for repeats: the same cause across runs, Needs-you items a standing flag could answer, `not verified` items that keep recurring, and findings a Review check raised (`review_check_raises`). Read the scoreboard's rejection totals and look for a reviewer that is often `wrong`. When the layer is `review`, add a scrubbed case under `evals/cases/` for that miss: the input, the wrong result, and nothing from the run that names a person, a home path or a token.
3. **Climb the fix ladder.** For each cause, take the first rung that holds:
   1. **Code, repo-local:** a script under `.harness/checks/` wired into `[done] extra`, a lint rule, a nav-doc fix, or an adapter config value. Apply it. The guard refuses an edit to `.harness/config.toml` while a run is active: wait for that run, or list the change for the owner.
   2. **A review check** in `.harness/review-checks.md`: `### RC-<n>`, a `Trigger:` that names a diff shape, and a `Check:` of at most two sentences. It is **replay-gated**:
      - Dispatch `harness:code-reviewer` on the escape's diff (the PR's merge commit, `gh pr view <pr> --json mergeCommit`) with only that check in the prompt. It must fire.
      - Then dispatch it on two clean runs' diffs. It must not fire there.
      - Record `fired_on_escape` and `misfires`.
   3. **Prose,** only once two runs show the same named signal (`signal_runs`). A prose rule whose escape recurs is replaced, not reworded.
   4. **The core plugin** (its scripts, skills, agents or hooks) is shared by every project, so the retro never edits it. Record a `core` candidate with `PROPOSE`, the escape, the change, and why code is the fix.
4. **Prune.** No net prose growth: removing a line moves its text verbatim to `.harness/notes/<date>.md`. Retire review checks that `scoreboard` marks `RETIRE candidate` (0 fires in 90 runs), at most 3 per week.
5. **Expire watches.** A `WATCH` from an earlier retro that didn't move its metric within two batches is reverted now. Record it as `DISCARD`, with the metric that didn't move.
6. **Record** the retro as JSON, then run `harness retro record --file <it>`:
   ```json
   {"bytes_before": 1234, "runs": ["ABC-1", "..."],
    "candidates": [{"id": "C1", "escape": "ABC-4 fix: fee rounding", "layer": "review", "kind": "code|check|prose|core",
                    "decision": "APPLY|WATCH|DISCARD|PROPOSE|RETIRE", "signal": "...", "signal_runs": [],
                    "fired_on_escape": true, "misfires": 0, "check": "RC-n", "change": "...", "why": "..."}],
    "escalations": []}
   ```
   When it prints `RETRO REFUSED`, fix what it names (usually prose growth or an ungated check) and record again. A recorded retro takes the after snapshot in the hub, so the before snapshot from step 1 can roll the change back. A refusal takes no after snapshot.
7. **Escalate to the owner only for** safety, product policy or external authority (`escalations`), plus any `PROPOSE` candidates. The script writes the proposals to `.harness/retro/proposals-<date>.md`.
8. **Report** with this box:
   ```
   **Read this**
   What: n runs, m escapes → k fixes (code x · checks y · prose z), prose a → b bytes
   Needs you: numbered PROPOSE / escalation items, or "Nothing needs you — retro applied."
   ```

Grades: **A** clean · **B** one owner code correction · **C** one fix round, a change request or a plan defect · **D** two or more fix rounds or code corrections.
