# Spec: review quality

**Status:** ready-for-agent

Source roadmap: `docs/plans/2026-12-review-roadmap.md` (settled decisions Q1–Q10). Vocabulary: `CONTEXT.md`, plus the roadmap's "New terms". Architecture: ADR 0001 (shared core + stack adapter), ADR 0002 (goal-first; no staged routers).

Ordered delivery, in ten tickets: 01 CI → 02 Sensitive paths → 03 Eval command → 04 Full eval set and baseline → 05 Every reviewer covers HEAD → 06 Round cap → 07 Pre-existing findings → 08 Rejection reasons → 09 Security reviewer → 10 Undo and Size. This spec is grouped by capability; each ticket names its stories. One ticket and one draft PR at a time; do not start the next until the prior one's boxes pass. This track goes before PR lifecycle tickets 03–07.

## Problem Statement

The owner reads every PR the harness delivers, and relies on two things to decide how hard to read: the harness's own review, and the Review depth it prints. Both can be wrong without anyone being told:

- **A run can talk its way down to `skim`.** The Lane and the Risk areas come from what the run declares and from words in the ticket contract. Nothing looks at the files that changed, so a PR that edits the login code can tell the owner to skim it.
- **Nobody is assigned to security.** One reviewer checks the contract, the other hunts for wrong results. An auth bypass or a leaked token is caught only by luck.
- **Review can go around forever.** The limit on rounds is a sentence in a skill. An Unattended run whose reviewer keeps finding things has no stop, and the owner is not told.
- **A reviewer can pass on code it never saw.** In the full lane, one of the two reviewers may have stopped several commits before the final one. Fixes made after review can go unchecked against the contract.
- **Old bugs are charged to new work.** A real bug in code the run did not touch blocks the PR. The run either widens the PR to fix it or rejects it as "not a bug", and the owner never hears about it.
- **Nobody knows whether the reviewers are any good.** A reviewer's prompt or model can change with no measurement, and nothing counts how often its findings are wrong.
- **The PR leaves out two things the owner needs:** how to undo the change, and how big it is.
- **This repo's own PRs are checked by hand.** Every other repo depends on these checkers, and nothing runs their tests automatically.

## Solution

- **CI.** Every PR to this repo runs the selftest.
- **Reviewer eval set.** A small set of diffs with planted bugs, and some clean ones. A command runs the real reviewers on them and records a Reviewer score. The selftest fails when a reviewer has changed since it was last scored.
- **Review rounds.** Review is counted in rounds. The first reads the whole diff, and later ones read only what is new. Every required reviewer must reach the final commit. A third or later round that ends with a P1/P2 open stops the run and asks the owner.
- **Finding origin and rejections.** A Pre-existing finding is reported to the owner and does not block. A script stops the tag from being used as an excuse. Rejected findings record why, so noise can be counted.
- **Sensitive paths.** Changed files are checked against a short list the owner always wants to read. A match raises Review depth and names the file, whatever the run declared.
- **Security reviewer.** A dedicated reviewer, required by a script whenever a Risk area is declared or a Sensitive path changed.
- **Undo and Size.** The `## Risk` section says how to undo the change and how big it is. Either can raise Review depth. Neither can lower it.

## User Stories

### CI

1. As the owner of this repo, I want every PR to run the selftest, so that a broken checker is caught before other repos use it.
2. As the owner, I want pushes to `main` to run it too, so that a bad merge shows at once.
3. As the owner, I want CI to need no model, API key or secret, so that it is free to run and leaks nothing.
4. As the owner, I want a test that fails only in CI to be fixed or reported, never skipped, so that a green run means the suite passed.
5. As the owner, I want to be told how to make the check required, so that I can turn it on myself.

### Reviewer eval set

6. As the owner, I want each reviewer scored on known bugs, so that I can tell whether a change made it better or worse.
7. As the owner, I want clean diffs in the set, so that a reviewer can't score well by flagging everything.
8. As the owner, I want today's reviewers scored before any prompt changes, so that later scores have something to be compared with.
9. As a contributor, I want the selftest to fail when I change a reviewer without scoring it, so that I can't forget.
10. As a contributor, I want the failure to name the reviewer and the command to run, so that I can fix it in one step.
11. As a contributor, I want to run one case or one reviewer, so that I can work on a prompt without paying for the whole set.
12. As a contributor, I want to repeat cases, so that I can tell a real drop from chance.
13. As a contributor, I want a worse score to be accepted only with a written reason, so that a drop is a decision and not an accident.
14. As a contributor, I want a reviewer that crashes or writes broken output to count as an error, so that a tooling fault never looks like a missed bug or a clean result.
15. As a reviewer agent, I want each case to give me exactly the inputs a real run gives me, so that the score says something about real runs.
16. As a fresh-eyes reviewer, I want no contract or run folder in an eval case, so that I stay as cold as I am in a run.
17. As a Retro, I want to add a scrubbed case for an Escape whose layer is `review`, so that the set grows from real misses.
18. As the owner, I want the cases to hold no private code, names, paths or tokens, so that they can be committed.
19. As the owner, I want to be asked before a scoring run spends tokens, so that cost is my choice.

### Review rounds

20. As an owner, I want a run to stop after a third round that ends with a P1/P2 open, so that a loop can't burn a night of tokens.
21. As an owner, I want the stop to list the open findings and the files that keep coming back, so that I can see whether the approach is wrong.
22. As an owner, I want to answer with one more round, a different approach or stop, so that the decision is mine.
23. As an owner, I want my answer recorded in my words, so that the run and the Retro can read it later.
24. As an owner, I want the stop to work like a Retry cap, so that Autopilot and Tower tell me the way they already do.
25. As an owner, I want one more round to mean exactly one, so that a single yes doesn't reopen the loop.
26. As an Unattended run, I want the cap to park me as an owner wait, so that I never open a dialog.
27. As a run, I want a clean round never to count against me, so that a good third round ends the review.
28. As a run, I want a P3 never to open or extend a round, so that polish can't hold delivery.
29. As a run, I want the count reset when the owner reports a fix or the base is merged in, so that new work gets its own rounds.
30. As an owner, I want every required reviewer to cover the final commit, so that a fix can't slip past the one that knows the contract.
31. As a run, I want to be told which reviewer is behind and which range it must read, so that I can send exactly that.
32. As a reviewer agent, I want a later round to give me only the new commits, so that I don't reread the whole change.
33. As a reviewer agent, I want to see earlier findings and what happened to them, so that I don't report one twice.
34. As a fresh-eyes reviewer, I want earlier findings without any plan or contract attached, so that I stay cold.
35. As a Done checker, I want to refuse a review whose range leaves a gap, so that no commit goes unread between rounds.
36. As an owner with older run folders, I want them to keep working, so that the change doesn't break a run in progress.
37. As a Retro, I want the Scorecard to count rounds and not review files, so that a full-lane run doesn't look twice as slow as it was.

### Finding origin and rejections

38. As an owner, I want a bug that was there before to reach me without blocking the PR, so that the ticket ships and I decide about the bug.
39. As an owner, I want every serious Pre-existing finding under Needs you, so that it isn't lost in a report file.
40. As a run, I want to leave an old bug alone, so that my PR stays inside its ticket.
41. As an owner, I want a script to refuse the pre-existing tag on a line the run added or changed, so that it can't be used to dodge a finding.
42. As a reviewer agent, I want it written down that old code this change newly breaks is `new`, so that I tag a forgotten caller correctly.
43. As a reviewer agent, I want to list every place the same bug appears in one finding, so that the run fixes them all at once.
44. As a run, I want resolving a finding as fixed to cover every place it lists, so that the same bug doesn't open another round.
45. As a run, I want to reject a finding as wrong, intentional or not worth it, so that the reason is exact.
46. As a Retro, I want rejections counted by reason and by reviewer, so that I can see which reviewer makes noise.
47. As an owner, I want those totals on the scoreboard, so that I can decide later whether findings need a second opinion before they are filed.

### Sensitive paths

48. As an owner, I want a PR that changes a risky file to say so even when the run didn't, so that I'm never told to skim it.
49. As an owner, I want the files named in the PR, so that I can go straight to them.
50. As an owner, I want CI workflows, Dockerfiles, migrations, auth and release files covered from the start, so that I'm protected before I configure anything.
51. As an owner, I want to add my repo's own paths, so that the list fits the project.
52. As an owner, I want the built-in list to stay in force when I add to it, so that a config edit can't weaken it by accident.
53. As an owner, I want ordinary files with similar names left out, so that the label keeps its meaning.
54. As a run, I want a match to leave my Lane alone, so that I don't owe a plan review for code that is already written.
55. As an owner, I want a deleted or renamed risky file to count, so that removing a check is as visible as editing it.
56. As an owner, I want doctor to warn about a glob that matches nothing, so that I notice a typo.
57. As an owner running harness-init, I want to be offered the setting, so that I know it exists.
58. As a Retro, I want the matches on the Scorecard, so that I can compare Escapes with what the owner was told to read.

### Security reviewer

59. As an owner, I want risky changes read by a reviewer that only looks for security holes, so that a shallow general review isn't all I have.
60. As an owner, I want a script to decide when it is needed, so that a run can't skip it.
61. As an owner, I want a harmless change to cost nothing extra, so that security review doesn't slow down copy edits.
62. As an owner, I want the quick lane covered too, so that a small auth change gets the same check.
63. As an owner, I want its P1/P2 findings to block until fixed or rejected with a reason, so that they carry the weight of any other finding.
64. As an owner, I want each finding to say who can do what, and how, so that I can judge it without being a specialist.
65. As an owner, I want no vague hardening advice, so that a finding always means a real hole.
66. As an owner, I want it never to open a secret file or repeat a secret's value, so that the review doesn't cause a leak.
67. As a run, I want a command that tells me which reviewers this round needs and what each must read, so that I don't work it out myself.
68. As a Done checker, I want a trigger that first fires late to require a security review of the whole diff, so that earlier commits aren't missed.
69. As the owner, I want it scored on planted security bugs, so that it is measured like the others from its first day.

### Undo and Size

70. As an owner, I want the PR to say how to undo the change, so that I know before I merge.
71. As an owner, I want real steps when a revert isn't enough, so that I don't find out about written data during an incident.
72. As an owner, I want a change that can't be undone labeled `read the diff`, so that I take my time on it.
73. As an owner, I want the size in the PR, so that I can plan the reading.
74. As an owner, I want a change over 1,000 lines labeled `read the diff`, so that a big PR is never called light.
75. As an owner, I want lock files and generated files left out of that limit, so that a dependency bump isn't treated as a big change.
76. As an owner, I want the handoff to say why a large ticket wasn't split, so that I can plan the next one better.
77. As a run, I want neither line to block finished work, so that size or a one-way change is a warning and not a wall.
78. As a run, I want the command that prints `## Risk` to print these lines too, so that I copy one block.

## Implementation Decisions

### Shared

- Every new rule is a checker that exits non-zero, in the Done checker's existing list of gates. A refusal names the exact reviewer, range, file or line that is missing or wrong.
- New terms go into the glossary in the PR that builds each one. "Review depth" is updated by the Sensitive paths and the Undo and Size tickets.
- The Lane rule, the draft-only rule, the force-push guard and the severity scale do not change.
- Scripts decide and agents judge. No checker calls a model; the only new command that does is the eval command.
- Names marked "proposed" may be changed in the ticket.

### CI

- One workflow on pull requests and pushes to `main`, with read-only permission. The scripts need a Unix file-locking module, so it runs on Linux, or on macOS if the suite turns out to need it.

### Reviewer eval set

- A case is a small base tree, a change, the contract and intent that the code reviewer reads, and an expectation: file, line and lowest acceptable severity. A clean case expects nothing.
- A finding catches the bug when it names the file within 5 lines of it, at that severity or higher. A P1 or P2 on a clean case is a false alarm.
- The eval command builds a throwaway git repo per case and starts each reviewer cold from its own agent file, with its own model and effort. It reaches the model through the harness's existing override for the model program, so tests can replace it.
- The score file holds, per reviewer: a fingerprint, model, caught, missed cases, false alarms, date and, for an accepted drop, the reason.
- The fingerprint covers the agent file, the findings schema it is told to follow, and the case set. A change to any of them makes the score out of date.
- The selftest compares fingerprints only. It never runs a reviewer.
- Scored reviewers: code and fresh, then security once it exists. Plan and design reviewers are not scored.

### Review rounds

- A Review round is one commit covered by every required reviewer: fresh in the quick lane, code and fresh in the full lane, and security when its trigger fires.
- A findings file states the commit its review started from. A reviewer's first review starts at the base, and each later one starts at the commit it last covered. Coverage of HEAD is an unbroken chain. A file with no starting commit counts as a whole-diff review only when it is that reviewer's first. A later one is refused, and one already in an older run folder covers nothing (gate-integrity 04; the owner kept this rule on 2026-12-29).
- A command (proposed: `harness review` status) lists the reviewers this round needs and the range each still has to read. The build skill dispatches what it lists.
- The cap is checked when a round's last required reviewer is recorded. Round 3 or later with a P1/P2 open sets an owner wait, writes one Needs-you entry and exits 3, like the Retry cap.
- The owner's answer is an owner event (proposed `another-round`) that allows one more round. Until it exists, a review at a new commit is refused, and clearing the wait does not lift the cap. It does not lower the Grade.
- An owner `fix` resets the count. `harness sync` does not: the owner decided so in PR lifecycle 05 (2026-12-28), because a run could otherwise sync its way out of the cap. Reviewing a merge that `sync` made with no conflict adds no round.
- Later rounds give each reviewer the earlier findings with their outcomes. The fresh-eyes reviewer gets only file, line and summary.

### Finding origin and rejections

- A code, fresh or security finding gains an optional origin, `new` (the default) or `pre-existing`, and an optional list of other instances.
- The recorder refuses `pre-existing` when the run added or changed the cited line since the merge base, or when that line does not exist at HEAD.
- A Pre-existing finding is left out of the open-findings gate and the round cap. At P1/P2 the handoff must name it as a `[risk]` item; at P3 the PR's Notes carry it.
- Rejecting takes a reason of `wrong`, `intentional` or `not-worth-it` as well as the note. Older records without one read as unknown, never as zero.

### Sensitive paths

- The built-in list is in the roadmap's "Defaults" section. A repo's config (proposed `[review] sensitive`) adds globs and cannot remove any. Matching ignores case.
- Matches come from the existing changed-files query, measured from the merge base. Deleted files and the old name of a renamed file count.
- The existing word patterns keep their one job, picking files for a declared area. They are too loose to be a trigger.
- The run's matches are saved with its state, so the Scorecard is still right after cleanup.

### Review depth, once Sensitive paths and Undo and Size are built

The first row that applies wins:

| When | Review depth |
|---|---|
| Full lane, an escalated run or an investigate run | read the diff |
| The change is one-way, or over 1,000 counted lines | read the diff |
| A Risk area is declared, or a Sensitive path changed | read the risky files, listing both sets |
| None of these | skim |

### Security reviewer

- A new reviewer agent on the code reviewer's model and effort, recorded under its own review kind, `security`.
- Trigger: any declared Risk area, or any Sensitive path in the diff, in either lane. It is worked out from run state and the diff each time, so a later commit can turn it on.
- The command that lists reviewers and ranges (see Review rounds) includes security when the trigger fires.

### Undo and Size

- The run gives the undo text to the command that prints `## Risk`. It is stored in run state, and both `pr` and `done` compare the body with it.
- The text is `revert the PR`, the steps needed, or `one-way — <why>`. The script checks that it is there and well formed, not that the steps work.
- Size is added lines, removed lines and files, from the merge base. The limit ignores lock files and files marked as generated; the printed line does not.

## Testing Decisions

- A good test drives the system from outside: it runs a command and asserts the exit code, the printed lines, the run folder and the Scorecard. It never calls an internal helper.
- What a model decides is tested only through what it leaves on disk, as the JAC-6 review replay does today.
- **Seam 1: the harness CLI on a throwaway repo** (exists). The shared fixture builds a checkout with a bare origin, a contract and the fake `gh`. Everything except CI and the eval command is tested here, through `init → lane → review → checks → prove → pr → done`.
  - Review rounds: one reviewer left behind; a range with a gap; a file with no starting commit; the cap at round 3; one more round; a reset by `fix`; a clean third round.
  - Findings: the tag refused on a changed line; a pre-existing P1 that passes `done` only when the handoff names it; instances; each rejection reason and its count.
  - Sensitive paths: an undeclared match, a config glob, a match beside a declared area, a deleted file, and similar names that must not match.
  - Security: each trigger in the quick lane, no trigger, a late trigger, and a security review that is behind HEAD.
  - Undo and Size: a plain revert, steps, one-way, an empty reason, a diff over the limit, and a large lock file that stays under it.
- **Seam 2: the eval command with a fake reviewer** (new, one). The command runs as a subprocess with the model program replaced by a script that writes chosen findings. Cases: caught, missed, false alarm, crash, broken output, and a worse score with and without a reason. The out-of-date check is tested on a copy of an agent file.
- The shared fixture adds the computed `## Risk` section for tests about something else. It will need a default undo text once Undo and Size lands, so that those tests stay unchanged.
- CI has no test of its own. Its proof is the green run on its own PR.
- Prior art: the Risk section tests, the review severity replay, the Retry cap tests in the harness suite, the learning tests for the Scorecard, and the fake programs already used for `gh`, `simctl` and `axe`.

## Out of Scope

- Two-person approval, trusted-author lists and CODEOWNERS.
- Merge queues, staged release and feature flags.
- Several agents voting on a finding, or a second agent confirming each one.
- A confidence score in the PR.
- A per-repo `REVIEW.md`.
- Nightly review of existing code, and a launch-readiness audit.
- Refusing or splitting a large PR.
- Changing how the Lane is chosen.
- Scoring the plan and design reviewers.
- Applying Sensitive paths to, or security-reviewing, the Forward-port's own tree. It stays covered by the Hotfix's review, as today.

## Further Notes

- **Order.** Sensitive paths come second because they close the gap this track was put first for. The baseline (04) comes before any prompt change. Tickets 05, 07 and 09 each change a reviewer or add one, so each ends with a new score.
- **Cost.** The eval command's proof run, the baseline and each re-score run real reviewers. Those tickets ask the owner first.
- **Limits.** Planted bugs are easier than real ones, so a score shows a reviewer got worse, not that it is good. Models also vary between runs, which is why a lower score can be accepted with a reason.
- **PR lifecycle 05.** `harness sync` uses these rounds: each reviewer reads on from the commit it last covered. It does not reset the count (see Review rounds above).
- **What to look at afterwards.** After five delivered runs, read the rounds per run, rejections by reason, and Escapes whose layer is `review`. Those numbers decide whether voting or a larger eval set is worth building.
- The idea for this track came from the owner's note on AI code review, which covers two public talks and the Claude Code team's post. The decisions adapt it to one owner, draft-only delivery and script-decided labels.
