---
name: build
description: One ticket → one worktree → proven, independently reviewed draft PR with a handoff. Usage — /harness:build <TICKET> [--hub <slug>] [--unattended] [--fix] | /harness:build --adhoc <slug> | /harness:build --investigate <TICKET> | --investigate --adhoc <slug>
disable-model-invocation: true
argument-hint: <TICKET> [--hub <slug>] [--unattended] [--fix] [--returned] [--answered] [--investigate]
---

# Build

**Goal:** turn one ticket into a draft PR where every acceptance item is proven on the final tree, the change has been reviewed by an agent that did not write it, and the handoff asks the owner only what no source settles. **The run is finished when `harness done <T>` exits 0.** Nothing else counts as finished: not a green build, and not your own judgement. That exit is your **claim**, not a delivery. A Verifier you did not start then checks the PR head with the base's check commands and runs each Proof's command again there, sends its own reviewers, and only its pass makes the run delivered. It believes nothing you recorded, so a claim that is not true fails there.

`harness` below means `python3 "<this skill's base directory>/scripts/harness.py"`. Write that full quoted path in every call, because shell variables don't persist between calls. `harness <cmd> --help` lists the arguments. Exit codes: 0 ok · 1 rule failed (read the output and fix it) · 2 usage error · 3 waiting on a question or a retry cap.

## Hard limits

1. **Edit only under ROOT**, the worktree path `init` prints. Run git as `git -C "<ROOT>"`. A hook refuses main-checkout edits while a run is active, and a `git push` straight to the base. Run `harness tripwire <T> check` before every commit.
2. **Delivery stops at a draft PR**, opened through `harness pr`. Marking it ready, merging, changing its base and picking reviewers belong to the owner, and the hooks refuse them, through `gh api`, GraphQL or a GitHub tool as well.
3. **Stage explicit paths.** Commits and PRs carry no tool attribution.
4. **Secret files** (`.env*`, keys, certs) are copied or sourced by scripts. Never open them.
5. **Disk is memory.** Every decision lands in the run folder. Scripts own `state.yaml`: `state --set` refuses a script-owned key and names its command, and a hook refuses a hand edit of any gate file ([run-files.md](references/run-files.md)). A resume reads the run folder, never the old conversation.
6. **Proof is honest.** Each item is proven by its planned method or recorded as `not-verified` with the reason, and disclosed in the handoff. Never relabel it.
7. **The author never reviews itself.** Reviews come from the reviewer agents, started cold.
8. **The hub is read-only** except for the clarify file, which you write only through `harness clarify`.
9. **Remote belongs to CI and humans.** No deploys, no remote migrations, and no writes to trackers or chat.
10. **A ticket id comes from the owner, either typed or by an Owner's edit.** Without one, the run is `--adhoc <slug>`.
11. **Unattended runs never open a dialog.** Questions go to `harness clarify`, and owner stops go to `harness wait`.
12. **Never weaken, skip or delete a test to get green (I6).** `harness done` fails when the final build ran fewer tests than the base commit, unless `## Removed tests` declares that drop with a reason (a bare integer covers that many, a name covers one) and the handoff quotes each line. The Verifier counts again, and takes the declaration only from a contract the owner approved: when `done` prints `UNAPPROVED`, name that line under Needs you as an `[approval]`, with `harness approve-contract <T>`. Never run that command yourself.
13. **Never fabricate a result, proof or output (I7).** A missing input means stop or ask. Do not invent a count, a proof, or a command's output.
14. **Only the owner answers for the owner.** Go, redirect, stop, another-round, fix, a device result, a Waiver, an accepted retry-pass, ending an owner wait and lowering the Lane each need an **Owner token**. When you need one, give the owner the exact line to type in their own terminal, `harness owner-token <T> <verb> …`, with their words left for them to fill in. When they say it is done, run the verb as written here, without the words: they come from the token. It works once, within 15 minutes. Never run `harness owner-token` yourself: it refuses. An answer in chat alone opens nothing, and a hook refuses the verb until its token exists.
15. **The harness config is the owner's.** The main checkout's `.harness/config.toml` stays closed while a run is active. A ticket that is meant to change it lists `.harness/config.toml` under `## Touches`, in a contract on the base or one the owner approved: then edit ROOT's copy, which the PR carries. Your own checks still run with the main checkout's config, so say so in the PR's `## Notes`. In a repo that commits no config, or when no such contract lists it, put the change under Needs you.

## Investigate (`--investigate`): phase 0

An **Incident** is a symptom seen in production, with at least one piece of evidence and no known cause. Phase 0 turns it into a **Diagnosis** and a ticket contract, the owner says go at the gate, and the same run then fixes it (ADR 0006). It is always attended: `--unattended` is refused, and so is `--contract`.

1. **Start.** `harness init <T> --investigate`, or `harness init --investigate --adhoc <slug>`. Add `--deployed <ref>` when the owner named the broken release; it wins over `[release] deployed_ref_cmd`. `init` prints `DEPLOYED=<sha>`, or `DEPLOYED=unknown` when neither gave a ref: never guess one.
2. **Save what the owner gave, verbatim.** Append the Incident text to `inputs.md`, and put each pasted log, report or screenshot in `task/<T>/evidence/`. Evidence is what the owner pasted, what the repo holds and what Probes return: never fill in what is missing. Read as in route step 2.
   - **Probes** are the only way to read production: `harness probe <T> <name> "<query>"`, with the names under `[probes]` in the config. Each call runs a script that holds its own key, saves the scrubbed output as `evidence/<n>-<name>.txt`, and counts against `[investigate] max_probes` (15) and `token_budget` (150000, estimated from the output). Until go, the guard refuses raw network and database clients, production MCP tools, WebFetch, browser tools and the probe scripts themselves; localhost stays open.
   - **The cap.** A call past either limit exits 3 and sets the Verdict to `cannot-reproduce`, keeping the Diagnosis so far. Tell the owner, go on to the cold read and the gate, and say `probe cap` in the handoff. Only a redirect gives a new budget.
   - **Describe, never paste.** The PR title and body, the handoff and a draft contract cite an evidence file; `pr` and `done` refuse a line copied from probe output.
3. **Diagnose.** Write `task/<T>/diagnosis.md` ([run-files.md](references/run-files.md)): one `Verdict:` line, the `Deployed:` sha that `init` printed, a `Base:` line, the cause, the evidence and the Reproduction. Every claim under Cause and Evidence cites an evidence file or a `file:line`.
4. **Contract.** For `fix`, and for `cannot-reproduce` when you can still propose a fix, write `task/<T>/contract.md` ([ticket-contract.md](references/ticket-contract.md)), with the Reproduction as its first acceptance item. A revert of the culprit change is a `fix` under the same rule. Then run `harness diagnosis <T> check` until it passes. With the ref still unknown it files a blocking question and exits 3 (not for `not-code`): ask the owner, record the answer with `harness clarify <T> answer`, then `harness init <T> --deployed <ref>`.
5. **Cold read.** Dispatch `harness:plan-reviewer` to review the Diagnosis, with ROOT, the run folder and the output path `task/<T>/reports/review-<n>-diagnosis.json`. Record it with `harness review <T> record --file <json>`. Settle every P1/P2 (`review resolve`). Any change to `diagnosis.md` or `contract.md` needs a new cold read.
6. **Gate.** `harness wait <T> owner "diagnosis"`. Show the owner the Verdict, cause, evidence, Reproduction, deployed sha, proposed base and open P3s, and ask: **go, redirect or stop**. Their answer is `harness owner-token <T> go|redirect|stop "<their words>"`, from their own terminal; then run `harness owner <T> go|redirect|stop`. A go confirms the proposed base; they add `--base main|hotfix` to choose the other one. A go is for the Diagnosis and contract as they read then: after a change it needs a new token.
   - **go** on `fix` → `contract.md` becomes the run's contract. Continue the route below from step 3; the lane is always full, and `intent.md` still gets its own plan review.
   - **go** on `cannot-reproduce` → the same, with the Reproduction recorded `not-verified`: say so in the handoff, on one line.
   - **go** on `not-code` or `elsewhere` → the owner has seen it; end the run as below.
   - **redirect** → append their words to `inputs.md`, go back to step 3, and pass the gate again.
   - **stop** → nothing is built. A Verdict other than `fix` still ends as below.

**The culprit.** When the evidence shows which PR caused the Incident, add `Culprit: <PR url or #number>` and `Missed by: <layer>` to the Diagnosis, and show both at the gate. On go, a PR an earlier harness run delivered is recorded as an Escape (an owner `fix`) on that run; for any other, nothing is recorded and the output says so. Don't record it by hand.

**The base.** Propose `Base: main` when main still has the bug and the next release is soon enough, and `Base: hotfix` (the **Hotfix**, built on the deployed ref) otherwise. The contract's `## Repo reality` must be true on that base.
- **main** is an ordinary run: nothing moves.
- **hotfix**: go moves ROOT to `hotfix/<T>` at the deployed sha, and `pr` opens the draft against the release branch from `[release] branch_template`. It refuses to move a branch that already has commits.
- No template, a slot it cannot fill, or no such branch on the remote (or one without the deployed commit): exit 3 with a blocking question. Ask the owner, record the answer with `harness clarify`, then `harness init <T> --release-branch <name>`, or let them create the branch. **Never create or push a release branch.**
- A Hotfix also owes a **Forward-port**, below. `done` refuses without it.

**The Forward-port** (Hotfix runs, once the Hotfix PR is open at route step 9):
1. `harness forward-port <T>` makes a second worktree on main (`FORWARD_PORT_ROOT`) and cherry-picks the Hotfix's commits there. Run it again after any new Hotfix commit.
2. **A conflict** exits 3 and waits on the owner, with nothing applied. They resolve and commit it; never resolve it yourself. Then run `forward-port` again.
3. Prove the Reproduction there: `harness prove <T> A1 --method <m> --reproduction --forward-port --cmd "<the check>"`. It must fail on main as it was before the pick and pass after. When it passes on main already, it records `not-verified` and the handoff says `Forward-port: main never had the bug`. Any other `not-verified` is said as `The Forward-port Reproduction is not-verified: <why>`.
4. Write `task/<T>/pr-body-forward-port.md` (`## What`, `## Proof` with a line for each item reproduced there, `## Notes`), then `harness pr <T> --forward-port --title "<T>: <title> (main)" --body-file <it>`. Both PRs stay drafts.
Only the Reproduction is proven on that tree: say in the handoff that checks and review covered the Hotfix, not the Forward-port.

The **Verdicts**, exactly one per Diagnosis:

| Verdict | means |
|---|---|
| `fix` | the cause is in this repo |
| `not-code` | config, infra, data or a third party; no PR |
| `cannot-reproduce` | the evidence does not let you show the failure |
| `elsewhere` | the cause is in another repo, or needs several tickets; never fix part of it here |

`intent` and `pr` refuse before go, and always for `not-code` and `elsewhere`.

**Proving the Reproduction.** At route step 8, prove the first item with `harness prove <T> A1 --method <unit|e2e|api> --reproduction --cmd "<the check>"`. It runs the command in a scratch worktree of the deployed ref, where it must fail, and then in ROOT, where it must pass; both logs are kept. A revert is proven the same way.
- The test files this run added or changed (a `test/`, `tests/`, `__tests__/` or `*Tests/` folder, a top-level `spec/`, or a name like `test_x.py`, `x.test.ts`, `x_spec.rb`, `XTests.swift`) are copied into the deployed worktree first. Anything else the check needs is not there.
- Read the `DEPLOYED` line and its log: the failure must be the Incident, not a missing import or fixture.
- A command that passes on the deployed ref records `not-verified`, never pass. So do 0 tests, a failed `setup`, a command that is not found or is killed there, a missing import or refused connection, and a failure the adapter classes `BUILD_FAIL`, `ENV_*` or `UNVERIFIABLE`.
- `{root}` is the tree being run. `{port}` and `{inspector}` are refused: that server runs ROOT's code.
- When no command can show it: `--reproduction --result not-verified --note "<why>"`.
- `done` wants it proven on the final tree, or `not-verified` and said on one line of the handoff: `The Reproduction is not-verified: <why>`.

**Ending without a PR** (`not-code`, `elsewhere`, or `cannot-reproduce` answered with stop): change nothing in the repo, write `handoff.md` ([run-files.md](references/run-files.md)), and run `harness done <T>`. It checks the Diagnosis, the owner's answer and the handoff, and asks for no PR. `harness cleanup <T>` then removes the worktree. It also removes a stopped `fix` run's.

## Route

Pick your own depth inside this route. The done checker is the bar.

1. **Start.** Run `harness init <T> [--hub <slug>] [--unattended] [--contract <file>]`.
   - If the ticket lives in Linear and has no contract file, run `autopilot ticket <ID> --contract <file>` and pass that file to `--contract`. `init` copies it into the run folder and records that path. The contract's shape is in [ticket-contract.md](references/ticket-contract.md).
   - The contract carries a `## Repo reality` table: each type, screen or module mapped to a `file:line` on base, or `MISSING — prerequisite: <ticket>`. `init` refuses a missing table, a `file:line` that is not on base, or a MISSING row with no prerequisite, and it stops before planning. `--no-reality-check` is the owner's override: it proceeds and journals the skip. An unattended run cannot pass it. `hub reality <repo> <contract>` runs the cold reader, which prints the table; the command writes it. The checker never calls a model.
   - `RESUME` → read `state.yaml`, the journal tail and `intent.md`, run `harness done <T>`, and continue from the first failing gate.
   - A second session's `init` exits non-zero while the holder's session is alive and its heartbeat is under 30 minutes old. The message names that holder. The holder is the parent of the one-shot shell (the shell's own pid dies with the call); a direct invoke is its own session. `CLAUDE_PID` is that session when it is set. Stop and ask the owner before `harness init <T> --take-over`; it journals the handover. An unattended run cannot pass it. A dead session, a different process start time, or a heartbeat older than 30 minutes is replaced and journaled without the flag. The holder's commands refresh the heartbeat, including while a long command is still running. `HARNESS_SESSION`, `HARNESS_API_SESSION`, or `CLAUDE_SESSION_ID` is written into `task/<T>/.lock` when one is set; none is required.
   - `NEW` → append the owner's ask verbatim to `inputs.md`.
2. **Read** before changing anything:
   - the contract (with a hub: `INDEX.md` → `DECISIONS.md` → the ticket → only what INDEX routes to)
   - the repo guides (`CLAUDE.md`, `AGENTS.md`, `README.md`)
   - `.harness/review-checks.md`
   - [ios.md](references/ios.md), when config says `adapter = "ios"`: simulator, UI driving, mock, tx, design and media rules.
   - [api.md](references/api.md), when config says `adapter = "api"`: per-run port-ledgered server (server+inspector pair; optional `[api] migrate` before boot; optional `[api] seed` for e2e fixtures; `coverage-map` tag select / `--generate` unmapped; `e2e` vitest runner; live `probe` calls with optional `--schema` / `--negatives`; secrets-cmp warn; OpenAPI health wait; `.harness-dev.log` cleared on stop/shutdown/cleanup; SessionEnd shutdown / gc), `{port}` / `{inspector}` in commands, OpenAPI contract-diff (done requires a diff for the final build when OpenAPI is configured; breaking lines must be declared under `## Breaking changes` and listed in the handoff). Secrets are copied by script (`worktree.copy`); never Read the secrets file.
3. **Lane.** Run `harness lane <T> --touches <categories> --modules <n> --open-questions <n>`, where the categories are public-schema, migration, auth, keys, value-transfer and user-data. The script decides the lane and keeps the categories: with `migration`, one acceptance item must be tagged `migration` and prove the upgrade path. If a quick run finds more work than it planned, run `harness lane <T> --escalate "<why>"` and continue as full. The Lane only rises: a later call that would lower it is refused and changes nothing, unless the owner ran `harness owner-token <T> lane quick "<why>"`. `review record`, `review status` and `done` refuse with `no Lane decided` until this step has run.
4. **Intent.** Write `task/<T>/intent.md` ([run-files.md](references/run-files.md)). It holds one acceptance item per contract item (2–6), each with exactly one proof method, a `Risk areas:` line, and `risk:<area>` tags where an area is declared. Run `harness intent <T>` before writing code; it refuses a missing line, a bare `risk` tag, and a count outside 2–6. In the full lane, dispatch `harness:plan-reviewer` and record its findings before writing code.
5. **Questions.** A fork that changes meaning, where no source settles it, is **blocking**: `harness clarify <T> ask --blocking`. Attended runs ask the owner in one batch: each question self-contained, recommendation first. A small fork is decided by you (`--assumed`) and listed under Decided for you. Record the answer with `harness clarify <T> answer <Qn> "<text>" --by owner --source session|linear|telegram`. The text is one line: join line breaks with spaces. Never edit the clarify file by hand. A second answer needs `--replace`; the journal keeps the old text.
6. **Build** in ROOT, committing in small steps. For focused checks, run `harness checks <T> --files <paths>`. A UI test this run added is run twice in the full-suite configuration (`harness checks <T>`, no `--files`) before review: a focused `-only-testing:` pass does not show how it behaves on parallel simulator clones.
7. **Review** the committed HEAD before verifying.
   - Run `harness review <T> status`. It prints the round and, for each required reviewer still behind, the range that reviewer has to read. Dispatch those, each with ROOT, that range, and an output path `task/<T>/reports/review-<n>-<kind>.json`.
   - Quick lane: `harness:fresh-eyes-reviewer`. Full lane: `harness:code-reviewer` and `harness:fresh-eyes-reviewer`. The first review of each starts at the base and reads the whole diff. Each later one starts at the commit that reviewer last covered and reads only the new commits.
   - When `review status` lists `security`, also dispatch `harness:security-reviewer` with the triggers that line names, as well as ROOT, the range and the output path. It is required in either lane when the intent names a Risk area or the diff touches a Sensitive path. Its first review starts at the base and reads the whole diff, including commits from before the trigger. Later ones read the new commits. Status names the trigger. `done` fails when that review does not cover HEAD.
   - The findings file names that start commit as `from`. Give each reviewer the earlier findings and what happened to them, and tell them not to repeat one. `fresh-eyes-reviewer` gets only file, line and summary, so it still sees no plan or contract.
   - Record each review with `harness review <T> record --file <json>`. A first review that does not start at the base, or a later one that names no `from` or leaves a gap, is refused. Fix P1/P2 findings, then `review resolve <id> --how fixed` or `--how rejected --reason wrong|intentional|not-worth-it --note "<why>"`. A rejection without one of those reasons is refused. Then run `review status` again and send the reviewers who are behind.
   - When round 3 or later ends with a P1 or P2 still open, `review record` exits 3, sets an owner wait, and writes one Needs-you entry. The entry lists the open findings and the files flagged in more than one round. A clean round does not, and neither does a P3. A pre-existing finding does not block, and it needs no resolving. Name each pre-existing P1 or P2 under Needs you as a `[risk]` item, and each pre-existing P3 in the PR `## Notes`. The count is the most commits any one required reviewer has covered, so committing between reviewers does not lower it, plus one for each claim the Verifier sent back. Rejecting findings or clearing the wait does not lift the cap. The owner allows exactly one more round with `harness owner-token <T> another-round "<their words>"`, or a tap in Tower; after the token, run `harness owner <T> another-round`; the cap lifts when that round ends with no P1 or P2 open. An owner `fix` resets the count. `done` refuses while the cap, or any other wait on the owner, is open. An unattended run parks on that wait; Autopilot shows it as blocked, with the reason.
8. **Verify once on the final candidate.**
   - Run `harness checks <T>` on the clean tree. If a failure looks like it already happens on base, run `harness checks <T> --baseline`: an identical failure on base counts as known-red: the same tests by name, and the same lines apart from durations, addresses, line numbers and passed-test totals. The handoff names each such check on a line that says `known-red`, as in `- known-red: test — <what also fails on base>`. Any other failure is yours to fix. Each failure is recorded with a failure class and a retry cap: `BUILD_FAIL`, `TEST_FAIL` and `RUNTIME_BROKEN` wait on the owner at the third in a row (exit 3, a Needs-you entry with the last evidence line). From then on `checks` and `prove --cmd` run nothing for that class until the owner answers with `harness owner-token <T> clear` and you run `harness wait <T> clear`, which allows one more try. `LINT` has no cap. An adapter `failure_class(step, output, run)` hook may refine the class; the generic adapter honours a `failure-class: NAME` line (`ENV_FLAKY` one free retry that does not count, `ENV_BLOCKED` stops that step only, `UNVERIFIABLE` records the item `not-verified`). A pass resets that class's count. The handoff lists each class with its count (`TEST_FAIL 2`).
   - A test that fails and then passes on an unchanged build is recorded as flaky (`FLAKY <name>`). Name it in the PR body and the handoff. If this run added or changed its file, fix it: `done` refuses otherwise. A failure that named its tests stays open until the command that failed passes, so after rewording a command, run the old one again too. A pass on an unchanged build whose failing output named no test blocks `done`: stop with `harness wait <T> owner "<which command>"`. The owner may accept that one retry-pass; `done` prints both commands. Then name its command in the PR body and the handoff. A later one blocks again.
   - Prove each item by its method:
     - `unit`, `e2e` and `api` items: `harness prove <T> A<n> --method <m> --cmd "<the test or call>"`. The command's exit decides the result, and its log becomes the evidence. Each item needs its own command: on one build, another item's command is refused. Commands are compared by the tests they select, so other flags don't make them distinct; a program the adapter doesn't know is compared by its words. An `api` command must call the local server: write `http://127.0.0.1:{port}/…` or use `harness api probe`. The harness records the calls, and refuses a command that made none.
     - `sim`, `mock`, `tx` and `device` items: `--result pass --evidence <file>`. Save the file under `task/<T>/verify/` (give a `ui-probe` that folder as OUT), and capture it again after any change to the tree: an older file is refused. A `device` pass with no evidence file is refused.
     - `static` items: `--result pass --note <path:line read>`. At least one citation from the repo root is required, each must exist in the build, and the line's text is stored with the proof.
     - Anything you can't prove: `--result not-verified --note <why>`. A risk item also needs the owner's Waiver: `harness owner-token <T> waive A<n> "<their words>"`, then `harness owner <T> waive A<n>`. A `## Waivers` line counts only in a contract on the base or one the owner approved, never one you wrote. Then the verify index, the PR `## Proof` line and the handoff must say WAIVED, not PASS.
     - A `device` item left `not-verified` also needs a passing companion: `harness prove <T> A<n> --method e2e --companion --cmd "<the XCUITest>"`. That row stays separate from the device result. `done` accepts it, or a plan review whose `exemptions` say why no simulator test can drive the item (camera, push, real hardware).
     - When the lane touches `migration`, the item tagged `migration` needs a passing `unit` or `e2e` test of the upgrade path, or `not-verified` with the reason, quoted in the handoff. `done` refuses anything else.
     - The Verifier runs each `--cmd` again on the PR head, in another worktree and against a server of its own. Write `{port}`, `{mock_port}` and `{root}`, name a secret by its variable (`Bearer $TOKEN`), and commit what the command needs. A `sim`, `tx` or `device` pass, `harness api …` as the command, and a pass with only an evidence file can't be replayed: `prove` prints `RUN-ATTESTED`, and that item's line in the PR's `## Proof` must say `Run-attested`. So prefer a command that can be replayed.
   - Run `harness verify-index <T>`.
   - Proofs belong to the build fingerprint: the tree's contents, plus on iOS the scheme, the claimed simulator, the pinned runtime and the Xcode version. Committing that same tree keeps them. Changing a tracked file, or those inputs, means proving again.
9. **Deliver.**
   - Write `task/<T>/pr-body.md`, with the `## Risk` section exactly as `harness risk <T> --undo "<text>"` prints it, then run `harness pr <T> --title "<T>: <title>" --body-file task/<T>/pr-body.md`. The undo text is `revert the PR`, the steps when a revert is not enough, or `one-way — <why>`. A migration, a changed config, or data already written usually needs more than `revert the PR`. The section names each Sensitive path and a `Size:` line. A Sensitive path means Review depth is at least `read the risky files` on a quick run. A one-way change, more than 1,000 counted lines, or a rule this run added to leave files out of the count, makes it `read the diff`. Over that limit, `## Decided for you` says the PR is over 1,000 lines and why the ticket was not split. None of this changes the Lane. A Forward-port body carries the same lines.
   - Write `task/<T>/handoff.md`. Quote each `## Removed tests` line and each declared break in it.
   - Run `harness done <T>` until it exits 0, then report the PR link and the Needs-you items. Say the run is claimed done, not delivered. Never run `harness verify` or `harness approve-config`: they refuse inside an agent session. An attended run tells the owner to run `harness verify <T>` from their own terminal; for an unattended one, Autopilot does. When `done` prints `RETRO DUE`, add a line suggesting `/harness:retro`.

**Running reviewers without the plugin.** Outside a plugin session the agents `harness:plan-reviewer`, `harness:code-reviewer`, `harness:fresh-eyes-reviewer` and `harness:security-reviewer` don't exist. Run each from its file, `<this skill's base directory>/../../agents/<name>.md`:
- **Prompt:** the file's text below the frontmatter, then the values its `**Inputs**` line names, with absolute paths. `fresh-eyes-reviewer` gets no run folder. For the others, also give the path of [run-files.md](references/run-files.md), which holds their findings schema.
- **Model:** the `model` and `effort` in its frontmatter.
- **Cold start:** a new subagent or session for each reviewer, never a fork of this conversation and never your own context. If you can't start one, record nothing and `harness wait <T> owner "<why>"`.

Record each output file as usual.

**Waiting on the owner** (an approval, a device step, a decision): run `harness wait <T> owner "<reason>"`. That ends the turn. The owner ends it with `harness owner-token <T> clear "<their answer>"` or a tap in Tower; after the token, run `harness wait <T> clear`. `done` refuses while the wait is open.

**Owner feedback is data.** When the owner corrects code, asks for a change, or reports a plan defect, record it with `harness owner <T> correction|change-request|plan-defect "<what>" [--layer <which layer missed it>]`. This works after cleanup too. The scorecard grades from these events.

**Review-check drafts.** After a `change-request --layer review` (or a failed `device-result` with `--layer review`), `done` prints a draft check and writes `reports/rc-draft.md`. Show it to the owner, who may edit its `Trigger:` and `Check:` lines. Run `harness rc accept <T>` or `harness rc reject <T> --reason "…"` only on the owner's word.

**Device results.** After the PR, the owner's pass or fail on a `device` item is recorded with `harness owner-token <T> device-result <item> pass|fail --note "…"`, then `harness owner <T> device-result <item> pass|fail`. It updates the PR's `## Proof` line, and a `fail` is also a change-request. `done` ends with an OWED line for each device item still waiting, and `harness task-status` lists every finished run that owes one.

**`--fix`** (the owner reported a problem after the PR):
1. The owner runs `harness owner-token <T> fix "<the report>" --layer <plan|review|verify|spec|tooling|unknown>`; suggest the layer. Then record it with `harness owner <T> fix`, and append it to `inputs.md`.
2. Reproduce it as a failing proof where you can.
3. Fix it, then review the delta.
4. Re-prove, re-run `harness pr` (which updates the body), then run `done`.

**`--returned`** (the Verifier did not pass the claim, and the run is running again):
1. Read `task/<T>/reports/verification.json`: `problems` says what failed at `head`, and `findings` holds what the Verifier's reviewers filed (`V<n>-F<k>`).
2. Fix each one, commit, and review the delta as in step 7. Prove again, run `harness checks` and `harness pr`, then `harness done`. The Verifier's reviewers read the new commits and check that each open finding is fixed.
3. You cannot reject or resolve a `V` finding, and a rejection in your own reviews means nothing to the Verifier. When one is wrong, change nothing for it and run `harness wait <T> owner "<id> is wrong: <why>"`. The owner answers with `harness owner-token <T> dismiss <id> --note "<why>"` and `harness verify <T> --dismiss <id>`, from their own terminal.
4. Each return counts as a Review round. At round 3 the run waits on the owner, as in step 7.

**`--answered`** (the owner answered this run's wait from Tower): the wait is over, and the tap says no more than that. Read the last lines of `journal.md` for what was allowed, and continue where the run stopped. If you needed a decision in words, ask again with `harness wait <T> owner "<question>"`.

**Journal** judgement calls with `harness note <T> decided "<statement>"`. The scripts journal everything else.

## Lessons that cost the most

- **0 tests ran is a failure.** A green run with no tests proves nothing.
- **A meaning-changing question answered by assumption costs a full fix round.** Make it blocking.
- **Review before verify.** Reviews find far more than verification does, and verifying twice is the expensive path.
- **A device or simulator named in a spec is a preference, not a gate.** Use what you have and say so.
- **Missing proof is disclosed, defects block.** `not-verified: <reason>` beats a relabeled proof.
- **ROOT comes from state.** `git rev-parse --show-toplevel` returns whichever tree the shell drifted into.
- **Shell that stays unattended:** quoted heredocs (`<<'EOF'`), quoted zsh globs, script files rather than `sh -c`, and literal paths for `rm`.
- **"Confirm my recommendation" is never an ask.** Decide it, and write it under Decided for you.
- **Hand off near 200k context.** A fresh session resumes cheaper from disk, so keep disk complete enough to resume.
