# 18: Migration lane needs an automated upgrade proof

**What to build:** Gap T14. JAC-6 deleted the template store at launch, a data-loss path, and checked it once by hand in the simulator. When the lane touches `migration`, the plan needs an acceptance item tagged `migration` with a non-static proof (a unit or `e2e` test of the upgrade path), or that item marked not verified with a written reason. `done` refuses a `migration` lane with neither, and the plan reviewer flags it first.

**Blocked by:** 06 (same `done` gate code).

**Status:** ready-for-agent

- [ ] A run whose lane touches `migration`, with no tagged item, is refused by `done`
- [ ] A tagged item with a passing unit or `e2e` proof passes
- [ ] A tagged item not verified with a reason passes, and the reason shows in the handoff
- [ ] A static proof on the tagged item is refused
- [ ] The plan-reviewer file has the rule
- [ ] `python3 selftest.py` passes
