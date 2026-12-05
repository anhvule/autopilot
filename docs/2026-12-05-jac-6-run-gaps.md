# Gap document: the JAC-6 run (Spendly)

Date: 2026-12-05 · Run: `Spendly/task/JAC-6` · PR: [anhvule/Spendly#1](https://github.com/anhvule/Spendly/pull/1) (draft) · Plugin used: local checkout `ticket/04-api-localhost-prove-redacted-auth` @ `54e8df3`

This reviews the first live end-to-end run on an iOS repo: a Linear ticket read, `harness-init` on a repo with no remote, then build, review, prove, PR and done. It lists what got in the way and what to change. It is a companion to `docs/2026-12-04-gap-analysis.md` on `main`, which checked the code against the source documents and did not do a live run.

Testing and proof gaps from this run, including the owner's review of PR #1, are in [2026-12-05-testing-gaps.md](2026-12-05-testing-gaps.md).

## 1. Verdict

The core loop worked. The run reached a draft PR in **47 minutes** (14:01 → 14:48), and `done` passed.

- **Worked:** resume from disk after a stop and a session switch, the blocking question, the lane script, plan review, two code and fresh-eyes review rounds (4 P2s found and fixed), build-fingerprinted proofs, the PR media branch, and an honest `not-verified` for the device item.
- **Got in the way:** a stale plugin checkout, Python 3.9, Linear access, a contract that described code the repo did not have, and missing tools (UI driver, named agents, a clarify-answer command).
- **Scorecard:** grade **B** (one tooling correction), 4 review records (plan + 2 rounds of code/fresh), P1 0 · P2 4 · P3 14, 3 of 4 items proven, 2 sessions, ~13.6M cache-read tokens.

## 2. How this was checked

- Read the run folder: `state.yaml`, `journal.md`, `clarify.md`, `scorecard.json`, `verify/INDEX.md`, `handoff.md`, `pr-body.md`, `logs/check-test.log`.
- Compared the plugin checkout with `origin/main` (`git rev-list`, `git show origin/main:…`).
- Took the session facts from this conversation: the commands run, their errors and the order of events.
- **Not checked:** the second session's transcript (the one that finished the run). Its steps are known only from the journal.

## 3. Timeline (where the time went)

| Time | Event | Friction |
|---|---|---|
| — | Read the ticket | Linear MCP needs `/mcp` auth; the browser pane hit a login wall; autopilot's `Linear` client found no key (no `LINEAR_API_KEY`, no `harness-linear` Keychain item). The owner had to create one. |
| — | `harness-init` | `python3` was 3.9, so every script failed on `tomllib`. No git remote, so a GitHub repo was created first. `bootstrap` dropped the build and test commands (G4). Doctor failed on the missing UI driver. |
| 14:01 | `init JAC-6` | The contract came from the Linear description inside a code fence; it was cleaned by hand. |
| 14:01–14:07 | Blocking Q1 | The contract assumed entries, a transaction list and currency formatting. The repo was the empty Xcode template. The owner chose "minimal foundation". |
| 14:07–14:10 | Lane, plan, plan review | The answer was written into `clarify.md` by hand (no command). Named reviewer agents were unavailable, so general agents ran the agent files. |
| — | Owner stop, switch to a plugin session | The new session was not logged in, and its guard hook crashed on Python 3.9. A fix was written against the stale checkout. |
| 14:16–14:39 | Build, review rounds | 4 P2s found and fixed. `tests_ran_regex` counted 0 under Xcode 27; the run waited on the owner to change it. |
| 14:38 | Simulator check | Upgrade launch only. Add, edit and delete were not driven: no UI driver. |
| 14:48 | PR and `done` | Passed with A4 `not-verified` (device). |

## 4. Gaps

**Priority:** **P1** broke or silently weakened this run · **P2** cost owner time or proof depth · **P3** friction.
**Size:** S (under a day), M (a few days), L (a week or more).

### 4.1 Environment and install

| ID | Gap | Evidence | Done when | P | Size |
|---|---|---|---|---|---|
| G1 | **The plugin ran from a stale feature-branch checkout**, 119 commits behind `origin/main`, with nothing to warn about it. `plugin.json` says `0.7.0` on both. Fixes already on main (Python launcher, Xcode test regex) were missing, and one was written again. | `git rev-list --count HEAD..origin/main` = 119 in `/Users/jackle/Documents/autopilot`; `harness_version: 0.7.0+51e3709a29` | `doctor` (and the guard, once per session) warns when the plugin root is not on `main` or is behind its remote. Better: load the plugin from an install or a dedicated `main` worktree, never the dev checkout. Bump the version on every merge. | P1 | S |
| G2 | **On Python 3.9 the guard hook crashed**, so none of its rules applied in the plugin session (secrets, draft-only, main-tree edits). The hook error was visible, but the session carried on. | `PreToolUse:Bash hook failed … No module named 'tomllib'`; already fixed on main by `hooks/launch.py`, absent from this checkout | Closed by G1 on main. Also: a hook that fails to start blocks the tool call (fail closed) rather than letting it through. | P1 | S |
| G3 | Scripts called by the skills (`python3 harness.py …`) also need 3.11+, and the skills say plain `python3`. | Every harness call in this session failed until `~/.local/bin/python3.12` was used by hand | Every entry script re-executes under 3.11+ (same launcher as the hook), with a test under `/usr/bin/python3`. Check on main whether `launch.py` covers the scripts as well as the hooks. | P2 | S |

### 4.2 Setup (`harness-init`)

| ID | Gap | Evidence | Done when | P | Size |
|---|---|---|---|---|---|
| G4 | `bootstrap --set a=… --set b=… --set c=…` keeps only the **last** `--set`. Typecheck and test came out empty; doctor then failed with "no [commands] test configured". | First bootstrap wrote only `tests_ran_regex`; the same values as one `--set a b c` worked | Repeated `--set` flags add up (`action="extend"`), with a test. | P2 | S |
| G5 | The iOS default `tests_ran_regex` matches nothing in Xcode 27 output. The log has neither `Executed N tests` nor `Test run with N tests`, only `Test case '…' passed|failed` lines. Doctor still reported PASS on base with the old regex, and the run had to wait on the owner. | `logs/check-test.log` (26 `Test case` lines, no summary line); `adapters/ios.py:85` here, `:200` on main (`Executed |Test run with`) | The default counts `Test case '…' (passed|failed)` too, with a fixture from real Xcode 27 output. Doctor's round trip fails when the count regex captures nothing. | P1 | S |
| G6 | No remote meant no PR target. `inspect` reported `remote: ""`, but `harness-init` doesn't say what to do. | `inspect` output | `harness-init` asks once whether to create a private GitHub repo, when there is no remote and `gh` is logged in. | P3 | S |
| G7 | The UI driver (`mobilebuildmcp`) isn't registered by default, so no simulator UI could be driven. A4's simulator evidence stops at "it launches". | Doctor FAIL; journal 14:38 | Doctor gives the exact command and `harness-init` registers it with the owner's yes, as its skill says. The run states early that sim proof depth will be reduced. | P2 | S |

### 4.3 Ticket intake (Linear → contract)

| ID | Gap | Evidence | Done when | P | Size |
|---|---|---|---|---|---|
| G8 | **There's no supported way to read one ticket by id.** `autopilot.Linear` only lists candidates for the owner. The run needed a hand-written script. | `/private/tmp/claude-501/s/276799157862/scratchpad/fetch_issue.py` | `autopilot.py ticket <ID> --contract <file>` (or `harness init <ID> --from linear`) fetches the issue and writes the contract. | P2 | S |
| G9 | `contract_text` keeps the code fence and backticks Linear wraps around text, and adds a `## Goal` heading above a description that already has its own sections. | Linear title `` `The home screen…` ``, description wrapped in ```` ``` ````; cleaned by hand | Fences and wrapping backticks are stripped; an existing `## Acceptance` section is kept as is. A fixture from a real Linear payload is added. | P3 | S |
| G10 | `state.yaml` `contract:` points at a temporary scratchpad path. The run has a copy (`contract.md`), but state does not point to it. | `contract: /private/tmp/claude-501/s/…/JAC-6.md` | `init --contract` copies the file into the run folder and records that path. | P2 | S |
| G11 | Linear access was not set up, and nothing said which path autopilot expects. Three routes were tried (MCP, browser, key). | No `~/.harness/`, no Keychain item | `autopilot check` (and `harness-init` when the owner uses Linear) checks for the key and prints the one `security add-generic-password` command. | P3 | S |

### 4.4 Contract quality (before a run starts)

| ID | Gap | Evidence | Done when | P | Size |
|---|---|---|---|---|---|
| G12 | **The contract described code the repo did not have** (expense entries, a transaction list, currency formatting). It had no `## Backend reality` section, and nothing checked it before `agent: ready` was set. Caught only by the run, as a blocking question that widened scope roughly 3×. | `clarify.md` Q1; `contract.md` has no Backend reality | Before a ticket may carry the ready marker: a cold read (the hub's `cold-reader`) against the target repo, plus a "repo reality" table (each assumed type or screen → `file:line` or MISSING). Autopilot refuses a ready ticket that has MISSING rows without a prerequisite ticket. | P1 | M |
| G13 | The widened scope (new model, store replacement, inline editing) shipped under a ticket titled for a month total. The PR is larger than its ticket. | PR #1 "What" section | When Q1's answer widens scope, the run records a scope note and suggests splitting it into a prerequisite ticket, as option C did. Track how often this happens in the scorecard. | P3 | S |

### 4.5 Run tooling

| ID | Gap | Evidence | Done when | P | Size |
|---|---|---|---|---|---|
| G14 | `harness clarify` has `ask` and `status` but no `answer`. An attended run's answer was written into `clarify.md` with an inline Python edit. | `clarify --help`; hand edit at 14:07 | `harness clarify <T> answer Q1 "<text>" --by owner --source session` updates status, answer and time, and journals it. | P2 | S |
| G15 | `lane --touches` takes a comma list; space-separated values fail with an unhelpful error. | `unrecognized arguments: migration` | Accept both forms (`nargs="+"`, split on commas). | P3 | S |
| G16 | Outside a plugin session, `harness:plan-reviewer`, `harness:code-reviewer` and `harness:fresh-eyes-reviewer` don't exist. The model and "start cold" rules were followed by hand. | General agents were given the agent file paths | The build skill says how to run each reviewer without the plugin (`claude -p --agents <file>` or the agent file as a prompt with its model), and `review record` checks that the review's `head` matches HEAD. | P3 | S |
| G17 | Two sessions can drive the same run. A second session started while the first was still active, and only an owner instruction kept them apart. | `scorecard.tokens.sessions = 2`; `task/JAC-6/.lock` exists but its scope is unclear | `init` on resume refuses (or asks to take over) while another live session holds the run lock, and records which session holds it. | P2 | S |

### 4.6 Proof

| ID | Gap | Evidence | Done when | P | Size |
|---|---|---|---|---|---|
| G18 | A4 (device) is owed by the owner, but nothing tracks it after the PR. Its steps are only in `handoff.md`. | `verify/INDEX.md` A4 not verified | `harness owner <T> device-pass A4 --note …` records the owner's result. `done` shows unresolved device items and the PR body updates to match. | P2 | S |
| G19 | Simulator proof could have covered most of A4 (add 12.50 → total) with a UI test even without the UI driver, but the plan only planned a manual simulator check. | `intent.md` step 5; no UI test added | The plan reviewer flags a `device` item when an XCUITest could prove the same behaviour in the simulator, and asks for an `e2e` companion proof. | P3 | S |

### 4.7 Owner repo hygiene (Spendly)

| ID | Gap | Evidence | Done when | P | Size |
|---|---|---|---|---|---|
| G20 | Spendly holds **two harnesses**: the older `/task` skills (`scripts/harness/`, `.claude/skills/task-*`, `.claude/.gate-passed`) and autopilot's `.harness/`. A session without the plugin is offered `/task`, not `/harness:build`. | `git status` in Spendly; the session's skill list | Pick one. If autopilot, remove or archive the `/task` harness. | P2 | S |
| G21 | The policy is solo, but `.harness/` and `.claude/settings.json` are still uncommitted, so the setup exists only on this Mac. | `git status` in Spendly | The owner commits them (solo policy), or `harness-init` lists them in its report as the skill says. | P3 | S |

## 5. What worked (keep)

- **Resume from disk.** After an owner stop and a switch of session, `init JAC-6` printed `RESUME` and the run continued from state, clarify and intent with nothing lost.
- **The blocking question.** A meaning-changing fork stopped the run once, with options and a recommendation, instead of being guessed.
- **Review before verify.** Code review found 4 P2s (store paths with encoded characters, a stale date after midnight, digits in other scripts, rounding on edit) that unit proofs would have missed.
- **Honest proof.** A4 is `not-verified` with the reason, in the index, the PR body and the handoff.
- **Owner feedback as data.** The regex fix is recorded as a tooling correction, so the grade reflects it.

## 6. Suggested order

1. **G1, G2, G5** (P1, S): point the plugin at an up-to-date `main` first. Several gaps may already be closed there. Then re-check G3 and G5 against main.
2. **G12** (P1, M): a repo-reality check before the ready marker. This is the gap that changed the run's size.
3. **G4, G8, G10, G14, G17, G18** (P2, S): small script fixes that remove the hand edits from this run.
4. The rest as P3 polish.

## 7. Note on the local fix

During the run, `skills/build/scripts/pyver.py`, `tests/test_pyver.py` and edits to `harness.py`, `hub.py`, `autopilot.py` and `tower.py` were made on the stale checkout to stop the `tomllib` crash. Main already solves this with `hooks/launch.py`. **Discard this patch** rather than merge it, unless G3 shows the scripts are still uncovered on main.
