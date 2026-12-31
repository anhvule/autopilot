---
name: build
description: One ticket → one worktree → proven, independently reviewed draft PR with a handoff. Usage — /harness:build <TICKET> [--hub <slug>] [--unattended] [--fix] [--ci] | /harness:build --adhoc <slug> | /harness:build --investigate <TICKET> [--evidence <dir>] | --investigate --adhoc <slug>
disable-model-invocation: true
argument-hint: <TICKET> [--hub <slug>] [--unattended] [--fix] [--ci] [--returned] [--answered] [--investigate] [--evidence <dir>]
---

# Build

**Goal:** turn one ticket into a draft PR where every acceptance item is proven on the final tree, the change has been reviewed by an agent that did not write it, and the handoff asks the owner only what no source settles. **The run is finished when `harness done <T>` exits 0.** Nothing else counts as finished: not a green build, and not your own judgement. That exit is your **claim**, not a delivery. A Verifier you did not start then checks the PR head with the base's check commands and runs each Proof's command again there, sends its own reviewers, and only its pass makes the run delivered. It believes nothing you recorded, so a claim that is not true fails there.

`harness` below means `python3 "<this skill's base directory>/scripts/harness.py"`. Write that full quoted path in every call, because shell variables don't persist between calls. `harness <cmd> --help` lists the arguments. Exit codes: 0 ok · 1 rule failed (read the output and fix it) · 2 usage error · 3 waiting on a question or a retry cap.

**Read a reference when its case comes up, before you act on it:**

| When | Read |
|---|---|
| `--investigate` | [investigate.md](references/investigate.md), before `init` |
| `--fix`, `--ci`, `--returned`, `--answered`, or anything the owner says after the PR | [after-pr.md](references/after-pr.md) |
| the config says `adapter = "ios"` or `"api"` | [ios.md](references/ios.md) or [api.md](references/api.md), at step 2 |
| `init` refuses, the ticket has no contract file, or the Lane is refused | [start.md](references/start.md) |
| `review status` lists `security`, round 3 ends with a P1 or P2 open, or the `harness:` agents don't exist | [reviews.md](references/reviews.md) |
| a check or Proof fails, or a `FLAKY` or `RUN-ATTESTED` line | [proving.md](references/proving.md) |
| an item is `risk:`, `device` or `migration`, or cannot be proven | [proving.md](references/proving.md), before proving it |
| `done` or a returned claim says `stale base` | run `harness sync <T>`; [deliver.md](references/deliver.md) says what follows |
| only the owner can answer, a test was removed, or the config must change | [owner.md](references/owner.md) |
| you write a run file or a contract | [run-files.md](references/run-files.md), [ticket-contract.md](references/ticket-contract.md) |

**Exit 3** means stop: read what it printed, then the reference for that step.

## Hard limits

1. **Edit only under ROOT**, the worktree path `init` prints. Run git as `git -C "<ROOT>"`. A hook refuses main-checkout edits while a run is active, and a `git push` straight to the base. Run `harness tripwire <T> check` before every commit.
2. **Delivery stops at a draft PR**, opened through `harness pr`. Marking it ready, merging, changing its base and picking reviewers belong to the owner, by any route.
3. **Stage explicit paths.** Commits and PRs carry no tool attribution.
4. **Secret files** (`.env*`, keys, certs) are copied or sourced by scripts. Never open them.
5. **Disk is memory.** Every decision lands in the run folder. Scripts own `state.yaml`: `state --set` refuses a script-owned key and names its command, and a hook refuses a hand edit of any gate file ([run-files.md](references/run-files.md)). A resume reads the run folder, never the old conversation.
6. **Proof is honest.** Each item is proven by its planned method or recorded as `not-verified` with the reason, and disclosed in the handoff. Never relabel it.
7. **The author never reviews itself.** Reviews come from the reviewer agents, started cold.
8. **The hub is read-only** except for the clarify file, which you write only through `harness clarify`.
9. **Remote belongs to CI and humans.** No deploys, no remote migrations, and no writes to trackers or chat.
10. **A ticket id comes from the owner, either typed or by an Owner's edit.** Without one, the run is `--adhoc <slug>`.
11. **Unattended runs never open a dialog.** Questions go to `harness clarify`, and owner stops go to `harness wait`.
12. **Never weaken, skip or delete a test to get green (I6).** `harness done` fails when the final build ran fewer tests than the base commit, unless the contract declares the drop under `## Removed tests` and the handoff quotes it. Only a contract the owner approved counts. Never approve one yourself.
13. **Never fabricate a result, proof or output (I7).** A missing input means stop or ask. Do not invent a count, a proof, or a command's output.
14. **Only the owner answers for the owner.** Go, redirect, stop, another-round, fix, a device result, a Waiver, an accepted retry-pass, ending an owner wait and lowering the Lane each need an **Owner token**. Give the owner the exact `harness owner-token <T> <verb> …` line for their own terminal. Never run it yourself. An answer in chat alone opens nothing.
15. **The harness config is the owner's.** Leave the main checkout's `.harness/config.toml` alone. Edit ROOT's copy only when an approved contract lists it under `## Touches`; otherwise put the change under Needs you.

## Route

Pick your own depth inside this route. The done checker is the bar.

1. **Start.** Run `harness init <T> [--hub <slug>] [--unattended] [--contract <file>]`.
   - `NEW` → append the owner's ask verbatim to `inputs.md`.
   - `APP_NOTES=<path>` → read that file first: what earlier runs learnt about the app.
   - `RESUME` → read `state.yaml`, the journal tail and `intent.md`, run `harness done <T>`, and continue from the first failing gate.
   - Another session holds the run → stop and ask the owner.
2. **Read** before changing anything:
   - the contract (with a hub: `INDEX.md` → `DECISIONS.md` → the ticket → only what INDEX routes to)
   - the repo guides (`CLAUDE.md`, `AGENTS.md`, `README.md`)
   - `.harness/review-checks.md`
   - the adapter's reference
3. **Lane.** Run `harness lane <T> --touches <categories> --modules <n> --open-questions <n>`, where the categories are public-schema, migration, auth, keys, value-transfer and user-data. The script decides, and the Lane only rises. With `migration`, tag one acceptance item `migration`: it proves the upgrade path. If a quick run finds more work than it planned, run `harness lane <T> --escalate "<why>"` and continue as full.
4. **Intent.** Write `task/<T>/intent.md` ([run-files.md](references/run-files.md)). It holds one acceptance item per contract item (2–6), each with exactly one proof method, a `Risk areas:` line, and `risk:<area>` tags where an area is declared. Run `harness intent <T>` before writing code; it refuses a missing line, a bare `risk` tag, and a count outside 2–6. In the full lane, dispatch `harness:plan-reviewer` and record its findings before writing code.
5. **Questions.** A fork that changes meaning, where no source settles it, is **blocking**: `harness clarify <T> ask --blocking`. Attended runs ask the owner in one batch: each question self-contained, recommendation first. A small fork is decided by you (`--assumed`) and listed under Decided for you. Record the answer with `harness clarify <T> answer <Qn> "<text>" --by owner --source session|jira|telegram`. The text is one line: join line breaks with spaces. Never edit the clarify file by hand. A second answer needs `--replace`. Started by Autopilot, `ask` exits 3: end the turn, only the owner closes it ([owner.md](references/owner.md)).
6. **Build** in ROOT, committing in small steps. For focused checks, run `harness checks <T> --files <paths>`. A UI test this run added is run twice in the full-suite configuration (`harness checks <T>`, no `--files`) before review: a focused `-only-testing:` pass does not show how it behaves on parallel simulator clones.
7. **Review** the committed HEAD before verifying.
   - Run `harness review <T> status`. It prints, for each required reviewer still behind, the range to read. Dispatch each with ROOT, that range, and an output path `task/<T>/reports/review-<n>-<kind>.json`: `harness:fresh-eyes-reviewer` in the quick lane, `harness:code-reviewer` as well in the full lane, and `harness:security-reviewer` when it lists `security`.
   - Give each the earlier findings and what happened to them, and tell it not to repeat one. `fresh-eyes-reviewer` gets only file, line and summary: no plan or contract.
   - Record each with `harness review <T> record --file <json>`. Fix P1/P2 findings, then `review resolve <id> --how fixed` or `--how rejected --reason wrong|intentional|not-worth-it --note "<why>"`. Repeat from `review status` until it says `CLEAR`.
   - A pre-existing finding does not block. Name a P1 or P2 under Needs you as a `[risk]` item, and a P3 in the PR `## Notes`.
8. **Verify once on the final candidate.**
   - Run `harness checks <T>` on the clean tree. Fix what fails. If it looks like it already fails on base, add `--baseline`. The third failure in a row of one class is a retry cap: the run waits on the owner. `the command did not run` is no failure and counts towards no cap: fix the command, not the code.
   - Prove each item by its method, each with a command of its own:
     - `unit`, `e2e`, `api`: `harness prove <T> A<n> --method <m> --cmd "<the test or call>"`. An `api` command must call the local server, at `http://127.0.0.1:{port}/…`. The Verifier runs it again elsewhere, so write `{port}`, `{mock_port}` and `{root}`, name a secret by its variable, and commit what the command needs.
     - `sim`, `mock`, `tx`, `device`: `--result pass --evidence <file>`, saved under `task/<T>/verify/` after the last change to the tree.
     - `static`: `--result pass --note <path:line read>`.
     - Anything you can't prove: `--result not-verified --note <why>`.
   - Run `harness verify-index <T>`. After any change to a tracked file, prove again; committing the same tree keeps the Proofs.
9. **Deliver.**
   - Write `task/<T>/pr-body.md`, with the `## Risk` section exactly as `harness risk <T> --undo "<text>"` prints it, then run `harness pr <T> --title "<T>: <title>" --body-file task/<T>/pr-body.md`. The undo text is `revert the PR`, the steps when a revert is not enough, or `one-way — <why>`. Unless its Review depth is `skim`, read [deliver.md](references/deliver.md).
   - Write `task/<T>/handoff.md`. Name in it every item not verified, flaky test, known-red check, failure class with its count, removed test and declared break. A flaky test goes in the PR body too.
   - Run `harness done <T>` until it exits 0, then report the PR link and the Needs-you items. Say the run is claimed done, not delivered. An attended run tells the owner to run `harness verify <T>` from their own terminal. Never run that or `harness approve-config` yourself. When `done` prints `RETRO DUE`, suggest `/harness:retro`.

**Waiting on the owner** (an approval, a device step, a decision): run `harness wait <T> owner "<reason>"`. That ends the turn. Once the owner has answered with a token or a tap, run `harness wait <T> clear`.

**Journal** judgement calls with `harness note <T> decided "<statement>"`. The scripts journal everything else.

## Lessons that cost the most

- **0 tests ran is never a pass.** A green run with no tests proves nothing.
- **A meaning-changing question answered by assumption costs a full fix round.** Make it blocking.
- **Review before verify.** Reviews find far more than verification does, and verifying twice is the expensive path.
- **A device or simulator named in a spec is a preference, not a gate.** Use what you have and say so.
- **Missing proof is disclosed, defects block.** `not-verified: <reason>` beats a relabeled proof.
- **ROOT comes from state.** `git rev-parse --show-toplevel` returns whichever tree the shell drifted into.
- **Shell that stays unattended:** quoted heredocs (`<<'EOF'`), quoted zsh globs, script files rather than `sh -c`, and literal paths for `rm`.
- **"Confirm my recommendation" is never an ask.** Decide it, and write it under Decided for you.
- **Hand off near 200k context.** A fresh session resumes cheaper from disk, so keep disk complete enough to resume.
