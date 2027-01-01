# 13: First live run

**What to build:** Milestone M2 (plan Q2, Q8, Q24). The harness's first run against live services, as a manual, scripted session.

1. The owner names one API repo and one iOS repo, a Linear team, and a Telegram bot.
2. Bootstrap both repos and set the simulator pin on this machine.
3. Write 2–3 small scratch tickets per repo in Linear, with owner's notes.
4. Run Autopilot to pick them up, with Roci as the owner channel (was: Tower in shadow mode; [ADR 0008](../../../docs/adr/0008-roci-is-the-owner-channel.md)).
5. Let each run go to a draft PR, a waiting state or a failure.

Every failure, stall or manual rescue becomes a row in `.scratch/harness-completion/live-run-findings.md`: what happened, the evidence, and the M3–M11 row it maps to, or a new row added to the plan. If the iOS app moves value but has no test wallet, the run uses mock proofs for the value paths and says so.

**Blocked by:** 02–12 (all of M1).

**Status:** in-progress (iOS half done)

**Progress (2026-12-05):** The iOS half ran as JAC-6 on Spendly ([anhvule/Spendly#1](https://github.com/anhvule/Spendly/pull/1), draft): an attended run from a Linear ticket to a draft PR and a passing `done`. Its findings are in [`live-run-findings.md`](../live-run-findings.md) and are planned in [jac-6-gap-closure](../../../docs/plans/2026-12-jac-6-gap-closure.md). Still owed: the API repo and its tickets, Autopilot dispatching from Linear, and Tower in shadow mode.

- [ ] Both repos bootstrapped; `doctor` passes on each
- [ ] At least four scratch tickets dispatched by Autopilot from Jira (reworded 2026-12-30, was: from Linear)
- [ ] Roci carried every wait, failure and delivery to the owner for the whole session (reworded 2026-12-29, was: Tower ran in shadow mode)
- [x] `live-run-findings.md` exists, and every row maps to a plan row (iOS half; the API half adds its rows)
- [ ] The plan's M3–M11 rows are updated with any reorder or new item the findings call for
- [ ] Proofs the run could not do (for example `tx` with no test wallet) are listed

**Plan for the rest (2026-12-29):** the API half, Autopilot's dispatch from Linear and the owner channel run as Live trial 1 of the [live-proving plan](../../../docs/plans/2026-12-live-proving.md): tickets [04](../../live-proving/issues/04-live-trial-setup.md) and [05](../../live-proving/issues/05-live-trial-1.md). The repos are Spendly and `cosmos-transit-backend`. This ticket closes with [06](../../live-proving/issues/06-trial-1-findings-fixed.md).
