# 09: The `--ci` build mode

**What to build:** A run can be told to fix its own delivered PR's CI failure or conflict without that counting against the owner's Grade. `/harness:build <T> --ci` records a `ci-fix` event and follows the usual route: reproduce the CI failure locally where possible, fix, review the delta, prove again, `pr`, `done`. A conflict goes through `sync`. A fix that would change what the PR does is a blocking clarify question, never a decision. The grading function ignores `ci-fix`; the Scorecard and Retro count it, so repeated CI-only failures surface. See roadmap capability E step 2 and spec stories 53–57.

**Blocked by:** 05 (`harness sync` merges the base in)

**Status:** done

**Trigger:** none fired. The owner lifted the hold on tickets 08 to 12 on 2026-12-29.

**Decided by the owner, 2026-12-29.**

- Any failed check is red, required or not (`pr_health`).
- An outage may be answered by restarting CI, once per commit. The run first has to show from the CI log that the failure came from outside its code.

**Where this differs from the text above:**

- The mode has a command of its own, `harness ci-fix <T>`, because `harness ci` is something else. It reads the PR's health from GitHub and refuses unless the PR is open, red or conflicted, and at the run's own head. A run cannot record a CI fix on its word alone.
- "Delivered" means the run has claimed done. Autopilot can start it before or after the Verification.
- The skill has the run read the failed log before it calls `ci-fix`, not after. A plain `ci-fix` reopens the run, and an outage must not.
- A CI fix pins nothing and asks for no Reproduction, unlike an owner `fix`.
- `ci-fix --rerun --log-line "<text>"` is the outage path. It leaves the run's status as it was.

**Choices the ticket left open:**

- The Review rounds start over only when a passing Verification exists for that head, and once per head. After a claim alone the count and the Verifier's returns stand, so claiming is no way out of the round cap. The delta can be reviewed in both cases.
- The same problem on the same head is one event. A second failing check, or a conflict after a red check, is another problem and another event.
- With several failed runs, each one's log needs one of the lines, and each line has to be in a log.
- When one failed check is not GitHub Actions, nothing is restarted and the run waits on the owner: the others would not turn the PR green.
- A restart GitHub refuses is not used up. One it did for some of the runs is, and waits on the owner.
- The restart, with the log line, is in the event, the journal and the handoff's `## Decided for you`. The PR body is not edited.
- A Hotfix that conflicts is refused, and the message gives the `harness wait` line for the owner. A Hotfix with red CI is fixed like any other.
- The Scorecard has a new key, `ci_fix` (`fixes`, `reruns`, `events`), and the scoreboard prints a line per event. `state --json` has no new key.
- The guard needed no new rule. `ci-fix` passes it, and its refusal of a hand edit of `owner-events.jsonl` now names the command.

**For ticket 10:**

- A wait on the owner after a refused restart is recorded on a run whose status is still `claimed-done` or `delivered`. Autopilot looks at `waiting` only while `done` is false, so it will not see this one by itself.
- A ticket that is blocked for red CI, whose run `ci-fix` has reopened, looks to `watch_open` like one answered from Tower: with an idle terminal it would type `--answered`.

**What `references/run-files.md` would need** (it is off limits here): the `ci-fix` event in `owner-events.jsonl`, with `text`, `problem`, `failing`, `head`, `at`, and for a restart `rerun` and `log`; and the Scorecard's `ci_fix`.

**Known limits:**

- Nothing stops a run from typing `gh run rerun` itself. The skill forbids it, and the guard does not refuse it.
- The harness checks that the text is in the log, and not that it means an outage. `error` would pass. The owner judges it.
- A run whose failure left no log, such as a workflow file GitHub could not start, cannot be restarted this way.
- `ci-fix` looks at the run's first PR. The Forward-port's own red CI or conflict is not seen.
- When the owner has already marked the PR ready, `ci-fix` works and `done` then refuses, because it wants a draft. An owner `fix` has the same limit.
- A CI fix on a run a retro has already seen does not bring that run back into the next one, as an Escape does.
- `skills/retro/SKILL.md` does not mention the new lines yet. The scoreboard it reads prints them.

- [x] `--ci` on a delivered run records a `ci-fix` event and resumes the route
- [x] The Grade is unchanged by any number of `ci-fix` events
- [x] The Scorecard counts `ci-fix` events and Retro's input includes them
- [x] A conflict in `--ci` mode is resolved through `sync` with its conflict rules
- [x] The build skill describes `--ci`, including that a behavior-changing fix is a blocking clarify question
- [x] `--ci` on a run with no delivered PR is refused with a usage error
- [x] Selftests cover the event, the Grade and the refusal; `python3 selftest.py` passes; plugin version bumped
