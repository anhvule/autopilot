# Investigate: phase 0 (`--investigate`)

Route steps are the ones in the build skill.

An **Incident** is a symptom seen in production, with at least one piece of evidence and no known cause. Phase 0 turns it into a **Diagnosis** and a ticket contract, the owner says go at the gate, and the same run then fixes it (ADR 0006). It is always attended: `--unattended` is refused, and so is `--contract`.

**Started by Autopilot.** With `--evidence <dir>`, or with `--answered`, `--returned` or `--ci` beside `--investigate`, the owner is not at this window but answers through another program. So never open a dialog. Ask with `harness clarify <T> ask --blocking` ([owner.md](owner.md)), or at the gate with exactly `harness wait <T> owner "diagnosis"`, and end the turn. `--investigate --answered` says that they answered: run `harness init <T>`, read `gate=`, the last lines of `journal.md` and `harness clarify <T> status`, and go on below with their go, redirect, stop or answer. Skip the owner token steps: the answer is applied already.

1. **Start.** `harness init <T> --investigate`, or `harness init --investigate --adhoc <slug>`. Add `--deployed <ref>` when the owner named the broken release; it wins over `[release] deployed_ref_cmd`. `init` prints `DEPLOYED=<sha>`, or `DEPLOYED=unknown` when neither gave a ref: never guess one.
   With `--evidence <dir>`, `init` also copies that folder into `evidence/` and the text of its `.md` files into `inputs.md`. The ticket's own text is there as `<T>.md`. Then skip the saving in step 2.
   When `init` prints `APP_NOTES=<path>`, read that file before anything else: it is what earlier runs learnt about moving through the app, and the owner approved each line.
2. **Save what the owner gave, verbatim.** Append the Incident text to `inputs.md`, and put each pasted log, report or screenshot in `task/<T>/evidence/`. Evidence is what the owner pasted, what the repo holds and what Probes return: never fill in what is missing. Read as in route step 2.
   - **Probes** are the only way to read production: `harness probe <T> <name> "<query>"`, with the names under `[probes]` in the config. Each call runs a script that holds its own key, saves the scrubbed output as `evidence/<n>-<name>.txt`, and counts against `[investigate] max_probes` (15) and `token_budget` (150000, estimated from the output). Until go, the guard refuses raw network and database clients, production MCP tools, WebFetch, browser tools and the probe scripts themselves; localhost stays open.
   - **The cap.** A call past either limit exits 3 and sets the Verdict to `cannot-reproduce`, keeping the Diagnosis so far. Tell the owner, go on to the cold read and the gate, and say `probe cap` in the handoff. Only a redirect gives a new budget.
   - **Describe, never paste.** The PR title and body, the handoff and a draft contract cite an evidence file; `pr` and `done` refuse a line copied from probe output.
3. **Diagnose.** Write `task/<T>/diagnosis.md` ([run-files.md](run-files.md)): one `Verdict:` line, the `Deployed:` sha that `init` printed, a `Base:` line, the cause, the evidence and the Reproduction. Every claim under Cause and Evidence cites an evidence file or a `file:line`. When a release is known that did not have the bug, prove the Reproduction against it now (**The control ref**, below), and add `## Culprit`. When the steps of the report do not show the failure, go up **The ladder**, below. Two more sections are optional: `## Tried`, a list of what else you did to reproduce it (the harness lists the tries of the ladder itself), and `## Notes`: what you learnt about moving through the app that the next run would need and the App notes do not say, such as how to reach a screen or which login works on the simulator. Those are proposed additions to the App notes; leave the section out when there are none. Another program reads Cause, Tried and Notes from `result.json`, which `harness wait … "diagnosis"` writes, so describe probe output there and never paste it.
4. **Contract.** For `fix`, and for `cannot-reproduce` when you can still propose a fix, write `task/<T>/contract.md` ([ticket-contract.md](ticket-contract.md)), with the Reproduction as its first acceptance item. A revert of the culprit change is a `fix` under the same rule. Then run `harness diagnosis <T> check` until it passes. With the ref still unknown it files a blocking question and exits 3 (not for `not-code`): ask the owner, record the answer with `harness clarify <T> answer`, then `harness init <T> --deployed <ref>`. Started by Autopilot, the question is theirs already: end the turn, and only take the ref from their answer.
5. **Cold read.** Dispatch `harness:plan-reviewer` to review the Diagnosis, with ROOT, the run folder and the output path `task/<T>/reports/review-<n>-diagnosis.json`. Record it with `harness review <T> record --file <json>`. Settle every P1/P2 (`review resolve`). Any change to `diagnosis.md` or `contract.md` needs a new cold read.
6. **Gate.** `harness wait <T> owner "diagnosis"`. Show the owner the Verdict, cause, evidence, Reproduction, a control that is not applicable and why, deployed sha, proposed base and open P3s, and ask: **go, redirect or stop**. Their answer is `harness owner-token <T> go|redirect|stop "<their words>"`, from their own terminal; then run `harness owner <T> go|redirect|stop`. A go confirms the proposed base; they add `--base main|hotfix` to choose the other one. A go is for the Diagnosis and contract as they read then: after a change it needs a new token.
   - **`## Notes`**, when the Diagnosis has them: show them too. The owner keeps them with `harness owner-token <T> app-notes "<their words>"`, apart from their answer to the gate; then run `harness owner <T> app-notes`, which adds them to `.harness/app-notes.md` in the main checkout. Without that token nothing is kept. Never write that file yourself: the guard refuses.
   - **`STILL OPEN`** after a go or redirect: the answer is recorded, but the run also waits on something it does not answer, such as a run cap. The line names it. End the turn, and go on with the answer below once that wait is over.
   - **go** on `fix` → `contract.md` becomes the run's contract. Continue the route in the build skill from step 3; the lane is always full, and `intent.md` still gets its own plan review.
   - **go** on `cannot-reproduce` → the same, with the Reproduction recorded `not-verified`: say so in the handoff, on one line.
   - **go** on `not-code` or `elsewhere` → the owner has seen it; end the run as below.
   - **redirect** → append their words to `inputs.md`, go back to step 3, and pass the gate again.
   - **stop** → nothing is built. A Verdict other than `fix` still ends as below.

**The ladder.** When the steps of the report do not show the failure, there are more ways to try, in this order. Each try is `harness try <T> <rung> "<what you try>"`, decided in one of two ways, or skipped:
- `--method <unit|e2e|api> --cmd "<the check>"`: the check runs in a scratch worktree of the deployed ref, under the rules of **Proving the Reproduction** below. A failure there is `reproduced` and a pass is `not reproduced`. A check that `could not run` says why, and reproduces nothing.
- `--recorded` (iOS): drive the simulator between `harness ios record start` and `stop`, run `harness ios record check` ([ios.md](ios.md)), then record the try. The check's answer decides it. One recording is one try.
- `--skip "<why it does not apply>"`, with nothing else, when a rung has nothing to offer here.

| Rung | What you try | What it costs |
|---|---|---|
| `steps` | the steps of the report, as they are | the Probe cap |
| `conditions` | the same under one condition of the crash events: OS version, device, low memory, orientation, locale, network off | the Probe cap |
| `sanitizers` | the same, built with a sanitizer | the Probe cap |
| `test-only-code` | code the release does not have, which forces the state | the owner is asked |
| `repeat` | the check up to `--times <n>` times, until it fails | the owner is asked |

- **In order.** A rung is refused until every rung below it was tried or skipped. A lower rung stays open.
- **The cap.** A try of the first three rungs is one call against `[investigate] max_probes`, and its log counts against `token_budget`: the same cap as the Probes. Past it the try exits 3, and phase 0 ends as it does for a Probe.
- **It stops at the first Reproduction.** After a `reproduced`, every other try is refused. Read the log. When the failure is the Incident, prove it: **The control ref** below, or after go **Proving the Reproduction**. When it is another failure, `harness try <T> set-aside "<why>"`, and the ladder goes on.
- **The owner is asked** before `test-only-code` and `repeat`. The command exits 3 with `WAITING-OWNER` and the cost in the question: end the turn. Their yes is `harness owner-token <T> clear "<their words>"`; then run `harness wait <T> clear` and the same command again. After `--answered` the wait is over already: run the same command again. One yes is one try, of exactly what was asked. Their no is a redirect or a stop.
- **Test-only code** goes in files named like tests: only those are carried to the deployed ref. A Diagnosis whose Reproduction needed it says `test-only code` under `## Reproduction`, and `harness diagnosis <T> check` refuses one that does not.
- **The simulator pin holds.** Skip a condition that needs a runtime or device the pin does not name. Never install one.
- `result.json` lists every try under `tried`, ahead of what `## Tried` says. A redirect, or another deployed ref, starts the ladder again.

**The control ref.** A ref believed good, such as the last release without the bug. Before the gate, and before any fix:
1. Write the check in ROOT as a test file, and run `harness prove <T> A1 --method <unit|e2e|api> --reproduction --good <ref> --cmd "<the check>"`. It runs in a scratch worktree of the deployed ref, where it must fail, and then in one of `<ref>`, where it must pass. The rules of **Proving the Reproduction** below hold for both.
2. Read both logs. `pass`: both halves were seen, and the result file says `proven` and `control: passed`, unless 4 applies. `also present`: it fails on both, so the bug is older than `<ref>`, or the check fails there for another reason: say which in the Diagnosis, and try an older ref when one is known. `not-verified`: a half could not be run, or nothing failed on the deployed ref.
3. After a `pass`, read the `git diff` it prints and write `## Culprit` in the Diagnosis: the change that caused the Incident, each claim with a `path:line` of a file in that diff, as it is on either side. When the diff does not show it, write `The diff did not settle it: <why>`. `harness diagnosis <T> check` wants one of the two.
4. **Not applicable.** A ref that does not have the feature the bug is in had nothing to compare, whatever the check did there. Write `## Culprit` after an `also present` or a check that could not load there too, when that may be why. When `<ref>` has none of the files `## Culprit` cites, `harness diagnosis <T> check` proposes it and wants one line beside the `Verdict:`:
   - `Control: not applicable, <why, in one sentence>`: the result file says `control: not-applicable` with your sentence as `control_reason`. The handoff says it too, on one line: `The control is not applicable, nothing was compared: <why>`.
   - `Control: applicable, <why>`: `<ref>` has the feature all the same, as when the file was only renamed or the change added one. The result stays as it was.
   When `<ref>` has some of those files nobody asks, and you may still write the first line. When it has them all, that line is refused. Never write that the bug "is not there" on a ref without the feature. Try a ref that has it when one is known.
5. When the diff is too large to show it, `harness bisect <T>` looks for the first bad commit between the two refs, with the same check, which has to be in ROOT still. The owner is asked first, with the builds named: at most `[investigate] bisect_builds` (8). Their yes is given as for **The ladder**.
   - `BISECT first bad commit <sha>`: name it under `## Culprit`.
   - `BISECT stopped at <n> builds`: it prints the range left. Write `The diff did not settle it: <that range>` under `## Culprit`, or ask again: the next bisect goes on from that range, on a new yes.
   - It also stops at a commit the check cannot run on, and when the control ref is on another branch and the check already fails where that branch left: then the bug is older than the diff.
6. Move the check to `task/<T>/evidence/` and leave ROOT clean: go may move ROOT to another base. Bring it back after go. The fix still owes the Reproduction on its own tree, without `--good`.
A redirect, or another deployed ref, asks for it again.

**The culprit's PR.** When the evidence shows which PR caused the Incident, add `Culprit: <PR url or #number>` and `Missed by: <layer>` to the Diagnosis, and show both at the gate. On go, a PR an earlier harness run delivered is recorded as an Escape (an owner `fix`) on that run; for any other, nothing is recorded and the output says so. Don't record it by hand.

## The base

**The base.** Propose `Base: main` when main still has the bug and the next release is soon enough, and `Base: hotfix` (the **Hotfix**, built on the deployed ref) otherwise. The contract's `## Repo reality` must be true on that base.
- **main** is an ordinary run: nothing moves.
- **hotfix**: go moves ROOT to `hotfix/<T>` at the deployed sha, and `pr` opens the draft against the release branch from `[release] branch_template`. It refuses to move a branch that already has commits.
- No template, a slot it cannot fill, or no such branch on the remote (or one without the deployed commit): exit 3 with a blocking question. Ask the owner, record the answer with `harness clarify`, then `harness init <T> --release-branch <name>`, or let them create the branch. Started by Autopilot, the question is theirs already, with a branch they named in an earlier run as the first choice: end the turn, and only take the name from their answer. The Verifier refuses a Hotfix onto a branch that `[release] branch_template` of the base's config (or the approved one) cannot give, so a name that does not fit also needs the owner to change that key: say so when you ask. **Never create or push a release branch.**
- A Hotfix also owes a **Forward-port**, below. `done` refuses until it is settled.

## The Forward-port

**The Forward-port** (Hotfix runs, once the Hotfix PR is open at route step 9):
1. `harness forward-port <T>` makes a second worktree on main (`FORWARD_PORT_ROOT`) and cherry-picks the Hotfix's commits there. Run it again after any new Hotfix commit.
2. **A conflict, or a main that has none of the changed files**, exits 3 and waits on the owner, with nothing applied: is there nothing to port, or do they want it on main? End the turn. They choose through Roci, or with `harness owner-token <T> forward-port nothing|bring "<their words>"`; after the token, run `harness owner <T> forward-port`. You cannot choose for them. Then run `forward-port` again.
   - **Nothing to port**: there is no second PR, so skip steps 3 and 4. Put `Forward-port: nothing to port, <why>` on one line under `## Notes` of the Hotfix's PR body, update that PR with `harness pr`, and put the same line in the handoff. `pr` and `done` ask for it.
   - **Bring it to main**: on a conflict the run waits again, now with the command the owner resolves it with. They resolve and commit it; never resolve it yourself.
3. Prove the Reproduction there: `harness prove <T> A1 --method <m> --reproduction --forward-port --cmd "<the check>"`. It must fail on main as it was before the pick and pass after. When it passes on main already, it records `not-verified` and the handoff says `Forward-port: main never had the bug`. Any other `not-verified` is said as `The Forward-port Reproduction is not-verified: <why>`.
4. Write `task/<T>/pr-body-forward-port.md` (`## What`, `## Proof` with a line for each item reproduced there, `## Notes`), then `harness pr <T> --forward-port --title "<T>: <title> (main)" --body-file <it>`. Both PRs stay drafts.
Only the Reproduction is proven on that tree: say in the handoff that checks and review covered the Hotfix, not the Forward-port.

## The Verdicts

The **Verdicts**, exactly one per Diagnosis:

| Verdict | means |
|---|---|
| `fix` | the cause is in this repo |
| `not-code` | config, infra, data or a third party; no PR |
| `cannot-reproduce` | the evidence does not let you show the failure |
| `elsewhere` | the cause is in another repo, or needs several tickets; never fix part of it here |

`intent` and `pr` refuse before go, and always for `not-code` and `elsewhere`.

## Proving the Reproduction

**Proving the Reproduction.** At route step 8, prove the first item with `harness prove <T> A1 --method <unit|e2e|api> --reproduction --cmd "<the check>"`. It runs the command in a scratch worktree of the deployed ref, where it must fail, and then in ROOT, where it must pass; both logs are kept. A revert is proven the same way.
- The test files this run added or changed (a `test/`, `tests/`, `__tests__/` or `*Tests/` folder, a top-level `spec/`, or a name like `test_x.py`, `x.test.ts`, `x_spec.rb`, `XTests.swift`) are copied into the deployed worktree first. Anything else the check needs is not there.
- Read the `DEPLOYED` line and its log: the failure must be the Incident, not a missing import or fixture.
- A command that passes on the deployed ref records `not-verified`, never pass. So do 0 tests, a failed `setup`, a command that is not found or is killed there, a missing import or refused connection, and a failure the adapter classes `BUILD_FAIL`, `ENV_*` or `UNVERIFIABLE`.
- `{root}` is the tree being run. `{port}` and `{inspector}` are refused: that server runs ROOT's code.
- **A crash on iOS** is recorded in phase 0, and a script checks it against the Incident ([ios.md](ios.md)). When no command can show the crash, a `[sim]` item rests on that check: `--method sim --reproduction --result pass --evidence <the same steps on this build>`.
- When no command can show it: `--reproduction --result not-verified --note "<why>"`.
- `done` wants it proven on the final tree, or `not-verified` and said on one line of the handoff: `The Reproduction is not-verified: <why>`.

## Ending without a PR

**Ending without a PR** (`not-code`, `elsewhere`, or `cannot-reproduce` answered with stop): change nothing in the repo, write `handoff.md` ([run-files.md](run-files.md)), and run `harness done <T>`. It checks the Diagnosis, the owner's answer and the handoff, and asks for no PR. `harness cleanup <T>` then removes the worktree. It also removes a stopped `fix` run's.
