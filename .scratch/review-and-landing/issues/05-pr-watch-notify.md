# 05: PR watch notify

**What to build:** Autopilot reads CI and mergeability on delivered PRs; red/conflict → blocked + notify once; green again → delivered. See roadmap capability E and pr-lifecycle ticket 08.

**Status:** done with wave 1

- [x] `Real.pr_health` / `summarize_pr_health`
- [x] `Pass.watch_delivered`
- [x] Autopilot selftests for red, conflict, recover
- [x] CONTEXT term PR watch
