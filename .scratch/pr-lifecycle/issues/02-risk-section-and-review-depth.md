# 02: Risk section with a scripted Review depth

**What to build:** Every draft PR tells the owner how hard to read it. The PR body carries a `## Risk` section naming the Lane, every name on the intent's `Risk areas:` line, and a Review depth the script computes: quick lane with no risk areas → skim; quick lane with any risk area → read the risky files (listed); full lane, including escalated and investigate runs → read the diff. A new `harness risk <T>` prints the exact lines, so the run copies them rather than guessing. `pr` and `done` refuse a body without the section, with an area missing, or with a depth other than the computed one. The Forward-port body follows the same rule. See roadmap capability A and spec stories 1–12.

**Blocked by:** 01 (changed-files query and a PR-body checker that reads the Run)

**Status:** ready-for-agent

- [ ] `harness risk <T>` prints the lane line, one line per risk area and the `Review depth:` line; for "read the risky files" it lists the changed files attributed to those areas
- [ ] `pr` refuses a body with no `## Risk`, a missing lane line, a missing risk area, or a softened or different Review depth, naming the missing or wrong line
- [ ] `done` applies the same rules to the PR body it reads back, so an edit after `pr` cannot drop the section
- [ ] Escalated and investigate runs always compute "read the diff"
- [ ] The Scorecard records the computed Review depth
- [ ] The PR-body format reference and the build skill describe the section
- [ ] "Review depth" is added to CONTEXT.md
- [ ] Selftests drive quick-no-area, quick-with-area and full runs through `pr` and `done`; `python3 selftest.py` passes; plugin version bumped
