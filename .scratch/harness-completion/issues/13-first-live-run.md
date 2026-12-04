# 13: First live run

**What to build:** Milestone M2 (plan Q2, Q8, Q24). The harness's first run against live services, as a manual, scripted session.

1. The owner names one API repo and one iOS repo, a Linear team, and a Telegram bot.
2. Bootstrap both repos and set the simulator pin on this machine.
3. Write 2–3 small scratch tickets per repo in Linear, with owner's notes.
4. Run Autopilot to pick them up, with Tower in shadow mode.
5. Let each run go to a draft PR, a waiting state or a failure.

Every failure, stall or manual rescue becomes a row in `.scratch/harness-completion/live-run-findings.md`: what happened, the evidence, and the M3–M11 row it maps to, or a new row added to the plan. If the iOS app moves value but has no test wallet, the run uses mock proofs for the value paths and says so.

**Blocked by:** 02–12 (all of M1).

**Status:** ready-for-agent

- [ ] Both repos bootstrapped; `doctor` passes on each
- [ ] At least four scratch tickets dispatched by Autopilot from Linear
- [ ] Tower ran in shadow mode for the whole session
- [ ] `live-run-findings.md` exists, and every row maps to a plan row
- [ ] The plan's M3–M11 rows are updated with any reorder or new item the findings call for
- [ ] Proofs the run could not do (for example `tx` with no test wallet) are listed
