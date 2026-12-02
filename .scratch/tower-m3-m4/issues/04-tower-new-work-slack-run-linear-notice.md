# 04: Tower new-work: Slack Run → hub task, Linear notice only

**What to build:** A Slack “my work” event reaches the phone with a Run button; tapping it starts a hub task. A Linear ticket only produces a notice — builds still need an Owner’s edit.

**Blocked by:** 01 (Tower Slack check-once ingest).

**Status:** resolved

- [x] Slack “my work” events include a Run button
- [x] Tapping Run starts a hub task (and does not start a build run)
- [x] A Linear new-work event produces a notice only
- [x] Linear never dispatches a run; builds still require an Owner’s edit
- [x] Selftest covers both paths
- [x] `python3 selftest.py` passes
