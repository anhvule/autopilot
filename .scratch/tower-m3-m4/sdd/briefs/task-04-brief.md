# 04: Tower new-work: Slack Run → hub task, Linear notice only

**What to build:** A Slack “my work” event reaches the phone with a Run button; tapping it starts a hub task. A Linear ticket only produces a notice — builds still need an Owner’s edit.

**Blocked by:** 01 (Tower Slack check-once ingest).

**Status:** ready-for-agent

- [ ] Slack “my work” events include a Run button
- [ ] Tapping Run starts a hub task (and does not start a build run)
- [ ] A Linear new-work event produces a notice only
- [ ] Linear never dispatches a run; builds still require an Owner’s edit
- [ ] Selftest covers both paths
- [ ] `python3 selftest.py` passes

## Plan context (binding)

From `docs/plans/2026-11-autopilot-and-tower.md`:
- Q19: Tapping new work in Slack starts a hub task. A Linear ticket only produces a notice, and builds still need an Owner's edit.
- New work: a Slack thread gets a "Run" button that starts a hub task. A Linear ticket gets a notice only.
- Hub never builds tickets; builds need Owner's edit / Ready marker.
- Vocabulary: Hub, Task, Owner’s edit, Ready marker

## Work location

Create/use worktree under `/Users/jackle/Documents/autopilot/.worktrees/04-tower-new-work-slack-run-linear-notice` on branch `ticket/04-tower-new-work-slack-run-linear-notice`, branched from the integration base after ticket 01 is merged into the working base you are given.
