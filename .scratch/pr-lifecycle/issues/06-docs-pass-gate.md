# 06: Docs pass gate

**What to build:** Public docs move with the code. A repo opts in with a config section mapping code globs to doc paths (proposed `[docs] watch`). `done` fails when the run changed a file matching a watched glob and did not change its doc, unless the PR body's `## Notes` has `Docs: none needed — <reason>` with a non-empty reason. Changed files are measured from the merge base, so base changes merged in by `sync` don't count. With no section configured, nothing changes. See roadmap capability D and spec stories 38–42, 45.

**Blocked by:** 01 (changed-files query and a PR-body checker that reads the Run)

**Status:** ready-for-agent

- [ ] With no docs section, `done` behaves as before
- [ ] A watched change without its doc fails `done`, naming the glob and the doc
- [ ] Changing the doc in the same run passes
- [ ] The waiver line with a reason passes; the waiver with an empty reason fails
- [ ] Files changed only on the base (merged in) do not trigger the gate
- [ ] The config reference documents the section
- [ ] Selftests cover each case on the fixture config; `python3 selftest.py` passes; plugin version bumped
