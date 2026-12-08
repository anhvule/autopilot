# 11: Run caps block a run without killing it

**What to build:** One stuck Unattended run can no longer burn the owner's quota or a whole night. Each repo can set a token cap and an hours cap per run. On each pass Autopilot reads a running run's usage so far (tokens from the existing transcript counter, time since dispatch). At either cap it sends the run an owner wait with reason `run cap: tokens` or `run cap: hours`, moves the ticket to blocked and notifies once. It never closes the terminal, so the worktree, run folder and context survive. Adopted runs are counted but never capped. See roadmap capability F and spec stories 61–62, 65–67, 69–70.

**Blocked by:** None (can start immediately, once the trigger fires)

**Status:** waiting-on-trigger

**Trigger:** one run whose Scorecard shows more than 2× the median tokens per run in its repo. Record that run here, then set the status to ready-for-agent.

- [ ] Per-repo config accepts a token cap and an hours cap; with neither set, nothing changes
- [ ] Autopilot's dependency interface gains a run-usage call returning tokens so far and dispatch time
- [ ] Reaching the token cap sends the owner wait, blocks the ticket and notifies once
- [ ] Reaching the hours cap does the same with its own reason
- [ ] The terminal is never closed or sent an interrupt
- [ ] An adopted run over a cap is not paused
- [ ] "Run cap" is added to CONTEXT.md
- [ ] Autopilot selftests cover both caps, the adopted run and no-config; `python3 selftest.py` passes; plugin version bumped
