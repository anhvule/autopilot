# 08: Tests never weakened (I6), never fabricated (I7)

**What to build:** API deep dive §7, I6 and I7. `harness done` compares the test count at the final build with the count at the base commit. A lower count fails unless the ticket contract declares the drop under `## Removed tests` with a reason. The handoff must list it, using the same check ticket 04 builds for declared breaks. An adapter that cannot count tests makes the gate say so; it never passes silently. The build skill's rules state I6 (never weaken, skip or delete a test to get green) and I7 (never fabricate a result, proof or output). The ticket contract reference documents the new section.

**Blocked by:** 04 (Contract diff gates done; declared breaks).

**Status:** ready-for-review

- [x] Fewer tests than base, undeclared → `done` fails and shows both counts
- [x] Fewer tests, declared with a reason and listed in the handoff → passes
- [x] Declared without a reason → fails
- [x] Same or more tests → passes
- [x] An adapter that cannot count → the gate says so and does not pass
- [x] I6 and I7 appear in the build skill's rules
- [x] Tested through `harness done` on the `Repo` fixture (test point B)
- [ ] `python3 selftest.py` passes
