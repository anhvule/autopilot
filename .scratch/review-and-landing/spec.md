# Spec: review integrity and landing after draft

**Status:** ready-for-agent

Source roadmap: `docs/plans/2026-12-review-and-landing-roadmap.md`. Vocabulary: `CONTEXT.md`.

Ordered delivery: A (round cap) → B (Revert) → C (finding classes) → D (security review) → E (PR watch notify). One draft PR may land A–E together when selftests cover each Done-when line.

## Problem Statement

The harness already proves the change, runs a cold reviewer, and labels Review depth. After a finding is posted, and after the draft exists, the videos keep going and the harness stops:

- Reviewer and author can loop without a hard stop; rounds are counted but not capped.
- Nothing requires a how-to-undo line on the PR.
- Findings have severity but no Important / Nit / Pre-existing class; open P3s may linger; style noise is not forbidden in the prompt.
- There is no security reviewer; security risk is only an intent area.
- Autopilot watches delivered PRs only for MERGED; red CI and conflicts raise nothing.

## Solution

Checkers and one Autopilot watch step:

- **A.** Cap Review rounds at 3 distinct HEADs; score `rounds_to_pass`; park for a different approach when still blocked.
- **B.** Require `## Revert` with a concrete undo line.
- **C.** Require a finding class tag; resolve every finding; drop style/diagnostics/cleanup in prompts.
- **D.** Add `kind: security` and a security-reviewer agent; require it on full lane and on quick+security.
- **E.** Autopilot reads CI and mergeability on delivered PRs; notifies once per state change; blocks the ticket when red or conflicted.

## Non-goals (this spec)

Auto-merge, marking ready, voting hunters, incident replay, REVIEW.md briefs, confidence table, `--ci` fix turns, canary watchers.
