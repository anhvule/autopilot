# Run files

Everything a run writes lives in `task/<T>/` in the main checkout. That folder is git-excluded, and code lives only in ROOT. The scripts own `state.yaml`, `journal.md`, `.lock`, `verify/` and `reports/reviews.json`. The guard refuses an Edit, a Write or a common shell write to the gate files among them (`GATE_FILES` in `gate_guard.py`), and names the command that writes each one. `.lock` records the one-shot shell's pid and start time, the session process (the shell's parent, or `CLAUDE_PID` when that is set) and its start time, a heartbeat, and a session id when the environment has one. You write the files below.

**State keys.** `harness state <T> --set KEY=VALUE` is for the values no script owns, and today those are:

- `unattended`
- the simulator, mock and local-server values an adapter reads (`sim_*`, `mock_*`, `api_*`), when its own command cannot repair them
- any key of your own

Every other key is **script-owned**: `--set` refuses it, changes nothing, and names the command that sets it. They are the status and delivery keys, the Lane, every review, round and waiting key, the run's identity, base and contract, the diagnosis gate, probe and Forward-port keys, `pr`, the `fail_`, `blocked_` and `known_red_` keys, the Size, undo and Sensitive path keys, and the tx arming.

## `diagnosis.md` (investigate runs)

```markdown
# <T> diagnosis

Verdict: fix
Deployed: 3f2a1c9
Base: main

## Cause
- `quote()` drops the fee when the amount has decimals (src/quote.ts:42)

## Evidence
- The crash report shows a 500 on `/quote` (evidence/crash.txt:12)
- The owner first saw it after Tuesday's release (inputs.md)

## Reproduction
`pnpm test quote-decimals` fails on 3f2a1c9 and should pass after the fix.
```

- **`Verdict:`** is one line: `fix`, `not-code`, `cannot-reproduce` or `elsewhere`.
- **`Deployed:`** is the 7–40 hex characters of the deployed commit, matching the run's `deployed_sha` (`init --deployed <ref>`, or `[release] deployed_ref_cmd`). Only `not-code` may omit it.
- **`Base:`** is the proposed base, `main` or `hotfix` (the deployed ref). No line means `main`. The owner confirms it at the gate, and the contract's `## Repo reality` is checked on it.
- **`Culprit:`** (optional) is the PR that caused the Incident: its URL, `#number` or `none`. **`Missed by:`** names the layer that should have caught it (`plan`, `review`, `verify`, `spec`, `tooling`, `unknown`; no line means `unknown`).
- Every bullet, table row and paragraph under **Cause** and **Evidence** is a claim, and each cites a file under `evidence/` (or `inputs.md`), or a `path:line` from the repo root. Fenced blocks are quotes, not claims. `cannot-reproduce` may leave Cause empty.
- `fix` also needs **Reproduction**, and `contract.md` beside it: 2–6 acceptance items and a true `## Repo reality` table.
- `harness diagnosis <T> check` enforces these.
- Probe output is saved as `evidence/<n>-<name>.txt`. Cite it; never copy its lines into the PR, handoff or draft contract. After a `probe cap`, the handoff says so.

A run that ends without a PR owes, beside the usual `handoff.md` shape:

| Verdict | also |
|---|---|
| `not-code` | the owner's steps, as `## Needs you` items |
| `cannot-reproduce` | `## Evidence so far` |
| `elsewhere` | `draft-contract.md` in the run folder (a `Repo:` line and 2–6 acceptance items), named in the handoff |

A Hotfix also writes `pr-body-forward-port.md`, in the shape of `pr-body.md`, with `## Proof` lines only for the items reproduced on the Forward-port. The script keeps those proofs in `verify/forward-port.jsonl`.

## `intent.md`

```markdown
# <T> intent

Risk areas: auth

## Acceptance
- A1 [unit] Quote endpoint returns 422 with code AMOUNT_TOO_LOW below the minimum
- A2 [api, risk:auth] Deposit quote is idempotent on the client's request id
- A3 [device] Buy flow shows the new fee line on a real phone

## Steps
1. <step> → files: <paths> → proves: A1

## Decided
- <statement, with source when one exists>
```

- One item per contract acceptance item, in the same order. The verify index fails when the counts differ.
- **Method** is the first tag, and exactly one per item:

  | method | means |
  |---|---|
  | `static` | reading the code is enough (types, config, copy) |
  | `unit` | a unit test that runs in `checks` |
  | `e2e` | an end-to-end test against a local server or app |
  | `api` | a live call to the local dev server, which the harness sees and records |
  | `sim` | driven in a simulator or browser |
  | `mock:<scenario>` | driven against the mock backend scenario; the real proof is owed by a named integration ticket |
  | `tx` | a value-moving action, only on an explicitly armed test account |
  | `device` | needs the owner's real device: record `not-verified` and list it as `[device]` in the handoff. Also record a passing `e2e` companion (`prove <id> --method e2e --companion --cmd "…"`), separate from that device result, unless the plan review exempts the item |

- How a pass gets recorded: `unit`, `e2e` and `api` only through `prove --cmd` (exit code and log decide); `sim`, `mock`, `tx` and `device` only with an `--evidence` file, which must sit under `task/<T>/verify/`, hold something, and be newer than the last change to the tree; `static` only with a `--note` citing what was read as `path:line` from the repo root; each citation must exist in the build, and its text is stored with the proof. A `--cmd` that selects the same tests as another item's current proof on this build is refused. For pytest, unittest, vitest, jest, `go test`, `cargo test`, `swift test` and `xcodebuild` selectors, only what narrows the tests is compared, so other flags, a wrapper such as `uv run`, `&& true` or `| tee` make nothing distinct. Any other program is compared by its words, less output-only flags. An `api` command runs behind a relay that records each answered request as `calls` (method, address without its query, status), and one that made no local call is refused. The relay sees a request to `{port}`, to the run's port written out, or from a client that honours `http_proxy`. A `device` pass is the device result. It does not replace the companion, and a companion does not replace it.
- Each row made by `--cmd` also keeps `replay`: the command with the run's worktree and ports as `{root}`, `{port}` and `{mock_port}`. The Verifier runs that on the PR head. `static` replays by reading its cited lines there. `sim`, `tx`, `device`, an evidence file with no command, a command through `harness`, and one whose secret was scrubbed do not replay: they are Run-attested, and the PR's `## Proof` line has to say so.
- **`migration`** tags the item that proves the upgrade path, as in `[unit, migration]`. When `harness lane --touches` named `migration`, `done` requires such an item, and each one needs a passing `unit` or `e2e` proof, or `not-verified` with the reason. The handoff must give that reason.
- **`Risk areas:`** is one line: `transactions`, `auth`, `persistence`, `money`, `security`, or `none`. `harness intent` refuses a missing line. It also refuses a contract or an intent with fewer than 2 or more than 6 acceptance items.
- **`risk:<area>`** tags the item that proves that area. A risk item can't be proven `static`. `transactions` needs a `tx` pass. The bare `risk` tag is refused; write `risk:<area>`.
- A risk item recorded `not-verified` fails `done` unless the owner waived it: a `## Waivers` line for its id, with their words in double quotes, in a contract on the base or one they approved, or a Waiver recorded with an Owner token. The verify index, the PR `## Proof` line and the handoff show that item as `WAIVED`, not `PASS`.

## Reviewer output: `reports/review-<n>-<kind>.json`

```json
{"kind": "code", "from": "<commit this review started at>", "head": "<full sha reviewed>",
 "findings": [{"severity": "P1", "file": "src/x.ts", "line": 42,
               "summary": "one sentence: what breaks and when", "check": "RC-3",
               "tags": ["data-integrity"], "origin": "new",
               "instances": [{"file": "src/y.ts", "line": 7}]}]}
```

- `kind` is one of `plan | diagnosis | code | fresh | security`. Code, fresh and security reviews must cover the current HEAD. `diagnosis` is the cold read of an investigate run's Diagnosis; it does not count as the plan review of `intent.md`.
- `from` is the commit the review started at. The first review of a reviewer starts at the run's base. Each later one starts at the commit that reviewer last covered, so no commit sits in a gap. Only a reviewer's first review may omit `from`: it counts as the whole diff. A later one without it is refused, and one already in an older run folder covers nothing. `harness review <T> status` prints `ROUND n`, where n is the most commits any one required reviewer has covered, and, for each required reviewer still behind, `<kind> <from>..<head>`. Fresh is required in the quick lane. Code and fresh are required in the full lane. Security is required in either lane when the intent names a Risk area or the diff touches a Sensitive path. Its first review starts at the base even when the trigger appears in a later commit, so it reads the whole diff. Status names the trigger. `done` names each reviewer that does not reach HEAD, with the range it still has to read.
- `check` is optional. Citing a Review check raises a P3 to P2.
- A plan review may include `"exemptions": [{"item": "A3", "reason": "needs the camera"}]` when no simulator test can drive that device item. `review record` keeps the reason. `done` reads the latest plan review: a later plan review that omits the item needs a companion again. Any other review kind with `exemptions` is refused. A blank reason is refused and nothing is written.
- `tags` is optional. Tag `data-integrity` when a user following the UI saves or shows a wrong amount, date or record.
- `origin` is `new` or `pre-existing`. Omit it and it means `new`. Any other value is refused. `pre-existing` is refused when the cited line does not exist at HEAD, or when this run added or changed it since the merge base. Old code this change newly breaks, such as a caller nobody updated, is `new`. A pre-existing finding does not block `done` or the round cap, and it needs no resolving. A pre-existing P1 or P2 must be named under the handoff's `## Needs you` as a `[risk]` item. A pre-existing P3 goes in the PR's `## Notes`.
- `instances` is optional: every other place the same bug appears, each `{file, line}`. `review status` shows them on the open finding. Resolving that finding as fixed covers every instance.
- Severity scale: P1 wrong or unsafe behavior a user would hit · P2 a defect or missing case that should block the merge · P3 polish. Any path where a user following the UI saves or shows a wrong amount, date or record is at least P2. `review record` refuses that finding below P2.
- Resolving a finding: `harness review <T> resolve <id> --how fixed`, or `--how rejected --reason wrong|intentional|not-worth-it --note "<why>"`. The note is still required. A rejection saved before reasons existed counts as `unknown` on the scorecard, not as zero and not as one of the three. The scoreboard adds those totals per reviewer, within one harness version.

## `reports/verification.json`

The Verifier writes this when a claim fails, and removes it after a pass: `head`, `problems` (one line each), and `findings`, the open ones its own reviewers filed, in the schema above with an id such as `V3-F1`. It is a copy for the run to read. Editing it changes nothing.

## `pr-body.md`

```markdown
## What
2–5 release-note lines.

## Proof
- A1 unit — `QuoteTests.testMinimum` passes
- A2 api — WAIVED: "no test wallet this week"
- A3 device — not verified: needs the owner's phone (in handoff)

## Notes
Statements only: assumed decisions, deferrals, open P3s.

## Risk
Lane: quick
Risk area: auth
Review depth: read the risky files
Undo: revert the PR
Size: +40 −2, 3 files
Sensitive path: src/login.py
- src/login.py
```

- When the base has `.github/workflows/harness-verify.yml`, `harness pr` adds a hidden block with the commands CI replays. Never write or edit it. After proving again, run `harness pr` again: CI replays what the PR lists.
- Every acceptance id must appear in `## Proof`. A line that says PASS for an item the verify index holds as WAIVED, not verified or failed is refused by `pr` and `done`. A device item the owner has since passed may say PASS.
- No tool attribution.
- `## Risk` is copied from `harness risk <T> --undo "<text>"`: the Lane, one line per name on `Risk areas:`, the Review depth, `Undo:`, `Size:`, and one `Sensitive path:` line per changed file that matches a built-in glob or `[review] sensitive`. The undo text is `revert the PR`, the steps when a revert is not enough, or `one-way — <why>`. `Size:` is added lines, removed lines and file count from the merge base (`Size: +40 −2, 3 files`). Lock files and files marked `linguist-generated` count in that line and not toward the 1,000-line limit. Only a `.gitattributes` rule already on the base does that. A `linguist-generated` rule this run adds, or a text file it marks `binary` or `-diff`, lowers nothing: the section names it on a `Size rule not used:` line, and the depth is `read the diff`. A quick run with no area and no Sensitive path is `skim`; a quick run with an area or a Sensitive path is `read the risky files`, followed by both sets of files with no duplicate. A full, escalated or investigate run, a one-way change, or more than 1,000 counted lines is `read the diff`. `pr` and `done` refuse a missing line or a different depth, undo or size, including on a Forward-port body. Over 1,000 counted lines, `## Decided for you` says the PR is over 1,000 lines and why the ticket was not split. Run it again after a commit or a lane change. Neither line changes the Lane.
- Repo-specific sections (for example `## Production impact`, or `Closes <T>`) come from the repo guide.

## `handoff.md`

```markdown
# <T> handoff

## Needs you
- [device] A3: on a real phone, open Buy → enter 10 → the fee line reads "Network fee". Takes ~2 min.

## Decided for you
- Rounded the fee to 2 decimals, matching the web app (DECISIONS #4).
```

- Needs-you items start with `[device]`, `[product]`, `[approval]` or `[risk]`, and each carries its own context, recommendation and one concrete ask.
- With no items, the section is exactly: `Nothing needs you from this run. It is claimed done, not yet verified.`
- Decided-for-you holds statements, never questions.
- Every `not-verified` item must be named somewhere in the handoff. A waived risk item is shown as `WAIVED` on the same line as its id, never as `PASS`.
- A failed `checks` step or `prove --cmd` records a **failure class** in `state.yaml` as `fail_<CLASS>: <count>`. The class is the step's (`BUILD_FAIL` for build, `TEST_FAIL` for test, `LINT` for lint, `RUNTIME_BROKEN` for server), unless the adapter's `failure_class` hook refines it (`ENV_FLAKY`, `ENV_BLOCKED`, `UNVERIFIABLE`). `BUILD_FAIL`, `TEST_FAIL`, `RUNTIME_BROKEN`, and a counted `ENV_FLAKY` stop on the third failure in a row. `LINT` has no cap. `ENV_FLAKY` gets one free retry per step that does not count (the failure and that retry leave the count at 0). `ENV_BLOCKED` stops that step, records why, and the other steps still run. The reason is kept on `blocked_typecheck`, `blocked_lint`, or `blocked_test` for a check, and on `blocked_item_<id>` for a proof; run it again with `--retry-blocked` on `checks` or on that `prove`. At the cap the class is kept on `waiting_cap`, and `checks` and `prove --cmd` exit 3 without running a step of that class. The owner's answer, given with an Owner token and applied with `harness wait <T> clear`, removes the cap and its Needs-you line and allows one more try; the count goes on from where it was until a pass. A known-red check does not count, and the same failure later does not count again. `UNVERIFIABLE` records the item as `not verified`. A pass resets that class's count to 0. The handoff lists every recorded class with its current count, including 0: `TEST_FAIL 2`.
- A **flaky test** is one that failed and then passed on a retry: the same `checks` test command, or the same `unit`/`e2e` `prove --cmd`, on an unchanged build or after changes only to prose files no other file names, or a vitest `--retry` pass in `api e2e`. Its name goes to `verify/flaky.jsonl` and the journal. The handoff and the PR body must name it, and `done` lists it. `done` refuses it when the run's diff against base added or changed the test's file.
- A failure that named its tests waits in `logs/flaky-pending.json` for a pass of the same command, or of one that covers it: `checks` without `--files` covers every earlier `checks` test run, and an `api e2e` run covers one of fewer tags. A pass of any other command settles nothing, and `done` names the command to run again. Changing or removing the failing test's own file settles it too. A pass after any other code change is a fix, not a flake. A retry-pass whose failing output named no test is kept with an empty `test`, and `done` refuses it until the owner accepts that row with an Owner token (`accepted` then holds their words, and the handoff and the PR body must name its command); an `ENV_FLAKY`, `ENV_BLOCKED` or `UNVERIFIABLE` failure that names no test is not a test result and is not kept.
- A **known-red** check is named on a line of the handoff that says `known-red`. The word alone does not disclose it.

## Clarify block (written by `harness clarify ask`)

```
## Q3
status: OPEN            # OPEN → ANSWERED | NEEDS-OWNER
blocking: true
asked: <date> (<stage>)
context: <the fork, what was read, why no source settles it>
options: A … / B …
assumed: <what the run does meanwhile; required when not blocking>
answer: · source: · answered: · answered_by: · cause:
```

The file goes to `<hub tasks>/<slug>/clarify/<T>.md` when the run has a hub, and to `task/<T>/clarify.md` otherwise. Record an answer with `harness clarify <T> answer <Qn> "<text>" --by owner --source session|linear|telegram`. That sets `status: ANSWERED`, `answer:`, `source:`, `answered:` and `answered_by:`. The text is one line: join line breaks with spaces. Never edit the clarify file by hand. `--replace` writes a new answer and keeps the old text in the journal.
