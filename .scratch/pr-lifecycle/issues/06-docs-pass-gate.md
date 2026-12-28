# 06: Docs pass gate

**What to build:** Public docs move with the code. A repo opts in with a config section mapping code globs to doc paths (proposed `[docs] watch`). `done` fails when the run changed a file matching a watched glob and did not change its doc, unless the PR body's `## Notes` has `Docs: none needed — <reason>` with a non-empty reason. Changed files are measured from the merge base, so base changes merged in by `sync` don't count. With no section configured, nothing changes. See roadmap capability D and spec stories 38–42, 45.

**Blocked by:** 01 (changed-files query and a PR-body checker that reads the Run)

**Status:** done

**Settled by the overseer's brief, 2026-12-28.** The ticket is older than the Verifier, the typed run state and `harness sync`.

- The config is `[docs] watch = { "<code glob>" = "<doc path>" }`, one doc path per glob. Globs match as Sensitive paths do (`risk.glob_match`), without regard to case.
- `harness pr` refuses as well as `done`, through one checker (`docs_pass.py`).
- The Verifier asks again: rules from the config on the base (or the Approved config), the diff of the PR head from where it left its target branch, and the PR body. It asks also when a CI pass counts. A refusal sends the claim back and is no Overstatement.
- A Hotfix follows the rule. The Forward-port's body is not asked again.

**Where this differs from the text above:**

- The waiver names its doc: `Docs: none needed for <doc path> — <reason>`, one line for each doc that did not move, not one line for the PR. This is the overseer's default: the owner did not answer the question.

**Choices the brief left open:**

- A doc path that is an empty string makes the table malformed, as a value that is not a string does.
- The waiver line starts its own line, after an optional list marker. A doc path is written plain, without backticks.
- A waiver inside an HTML comment does not count: the owner would not see it. An en dash is accepted as `—` is.
- A doc path is matched without regard to case, as the globs are.
- `bootstrap` writes `[docs] watch` back as a table. Before, a new `harness-init` run would have turned it into a string.
- From #88 (`f518e84`, `e817c66`): the flow and the cases of the unfilled reason, the deleted doc and the table that is none. Not ported: its own glob matcher, `config_problems` and `suggest` (ticket 07).

**Decided by the owner, 2026-12-28, for ticket 07:** rules are suggested only for clear matches, and `doctor` fails on any unknown key under `[docs]`.

**Known limits:**

- Closed by ticket 07: a mistyped glob, doc path or key (`wach`) switched the rule off, or kept it failing until waived. `doctor` now fails on each and names it. The gate itself still says nothing of an unknown key.
- Closed by ticket 07: `<!--` quoted in a code span or a fence hid a waiver below it.
- Nothing checks what a doc says: any change to it counts.
- `harness ci` does not ask. The Verifier does.
- A PR merged with a merge commit before the Verifier looks has no diff left from its base, so nothing is asked of it.
- A Hotfix PR is measured from the branch it targets, whatever that branch is.

- [x] With no docs section, `done` behaves as before
- [x] A watched change without its doc fails `done`, naming the glob and the doc
- [x] Changing the doc in the same run passes
- [x] The waiver line with a reason passes; the waiver with an empty reason fails
- [x] Files changed only on the base (merged in) do not trigger the gate
- [x] The config reference documents the section
- [x] Selftests cover each case on the fixture config; `python3 selftest.py` passes; plugin version bumped
