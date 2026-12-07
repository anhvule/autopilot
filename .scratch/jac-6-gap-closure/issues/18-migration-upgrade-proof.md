# 18: Migration lane needs an automated upgrade proof

**What to build:** Gap T14. JAC-6 deleted the template store at launch, a data-loss path, and checked it once by hand in the simulator. When the lane touches `migration`, the plan needs an acceptance item tagged `migration` with a non-static proof (a unit or `e2e` test of the upgrade path), or that item marked not verified with a written reason. `done` refuses a `migration` lane with neither, and the plan reviewer flags it first.

**Blocked by:** 06 (same `done` gate code).

**Status:** done

`harness lane` keeps the declared categories in `state.yaml` as `lane_touches`; an `--escalate` that names none keeps them. `done` has a `migration upgrade proof` gate: with `migration` declared, an intent item must be tagged `migration`, and each tagged item needs a passing `unit` or `e2e` proof, or `not-verified` with a reason. `sim`, `device` and other hand checks do not count as a pass. The handoff check requires the reason text of a not-verified migration item. A contract that only mentions "migration" does not arm the gate; the declaration does. The plan reviewer files a P2 when the item is missing. The version is `0.7.17`.

- [x] A run whose lane touches `migration`, with no tagged item, is refused by `done`
- [x] A tagged item with a passing unit or `e2e` proof passes
- [x] A tagged item not verified with a reason passes, and the reason shows in the handoff
- [x] A static proof on the tagged item is refused
- [x] The plan-reviewer file has the rule
- [x] `python3 selftest.py` passes — macOS Python 3.12: 711 passed, 2 failed. Both fail the same way on `main` (`test_ios.OtpTyping` killed-status, `test_plugin_freshness` main-worktree path). `tests/test_migration_proof.py`: 9 passed.
