# 03: Reproduction for `--fix`

**What to build:** When the owner reports a problem after the PR and the run goes into `--fix`, the fix must start from a check that failed before it. Recording an owner `fix` pins the PR head at that moment (proposed state key `fix_from_sha`, one per fix event). `prove --reproduction`, today refused outside investigate runs, is accepted on a run with an open owner fix, with "before" being the pinned head instead of the deployed ref; new test files are carried onto that tree as the Incident path already does. Fails before and passes after is a pass; passing before is `not-verified` ("did not reproduce before the fix"); a reproduction that can't be run is `not-verified` with a note. A new done gate refuses an open owner fix with no reproduction proof, and the Handoff names each `not-verified` one on one line. Incident behavior is unchanged. See roadmap capability B and spec stories 13–23.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `owner <T> fix` records the current PR head for that fix; two fixes are pinned separately
- [ ] `prove --reproduction` is accepted on a run with an open owner fix and refused, as today, on an ordinary run with none
- [ ] A reproduction that fails on the pinned head and passes on the fixed tree is recorded as pass
- [ ] A reproduction that already passes on the pinned head is recorded `not-verified`, never pass
- [ ] `done` fails while an owner fix has neither a reproduction proof nor a `not-verified` with a note
- [ ] The Handoff must name every `not-verified` reproduction on one line
- [ ] Investigate-run Reproductions against the deployed ref and on the Forward-port behave exactly as before
- [ ] The build skill's `--fix` step states the rule instead of "where you can"
- [ ] Selftests cover pass, passes-before, no-proof and two-fix cases; `python3 selftest.py` passes; plugin version bumped
