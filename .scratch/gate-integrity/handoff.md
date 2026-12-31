# Gate integrity: handoff between sessions

Read this, then `spec.md`, then only the tickets in your batch. Work a small batch, commit one ticket at a time, push, and update this file.

## Where it stands

| Ticket | State |
|---|---|
| 01–10, 18, 19 | done, one commit each |
| 24 | done, five commits (the gates, two for the port lock, the port ranges in the suite, a handoff note) |
| 23 | done, one commit and two handoff notes |
| 20 | done, three commits (siblings with generic and iOS, then API, then the contract step) |
| 11 | done, two commits and two handoff notes |
| 13 | done, one commit and a handoff note |
| 12 | done, one commit and a handoff note |
| 14 | done, one commit and a handoff note |
| 15 | done, one commit and a handoff note |
| 16 | done: the code is merged, and the scores came later, on 2026-12-29 (see below) |
| 17 | done, one commit and a handoff note |
| 21 | done in two PRs, both merged |
| 22 | done in three PRs; the last two reached the base through a fourth, #113 (see below) |
| 25 | done in two PRs, both merged: #114 and #115 (see below) |
| 26 | done in one PR into `main`, from `gate-integrity/26-scorecards-read-the-verification` |

18 and 19 came first because neither is blocked and both help the rest: a faster suite, and a core module for new code to import.

Milestones M1 and M2 are finished. M3 is finished; 16's scores came later. M4 is finished. 08 (PR #95), 09 (PR #96), 10 (PR #98), 24 (PR #99), 23 (PR #100), 11 (PR #101), 13 (PR #102), 12 (PR #103), 14 (PR #104), 15 (PR #105), 16 (PR #106), 17 (PR #107), 21 (PRs #108 and #109), 22 (PRs #110 and #113) and 25 (PRs #114 and #115) are merged into `setup/matt-pocock-skills`.

Tickets 23 (a Team repo's config) and 24 (the done gates nobody rechecks) were added on 2026-12-26, for two gaps 08 left.

**The scores exist since 2026-12-29.** The owner closed 16 without them on 2026-12-28; [live-proving 02](../live-proving/issues/02-reviewer-baseline-scores.md) ran them and committed `evals/scores.json`. On 11 planted bugs and 3 clean cases:

| Reviewer | Caught | Missed | False alarms |
|---|---|---|---|
| `code-reviewer` | 10 of 11 | `old-bug` | `clean-comment` |
| `fresh-eyes-reviewer` | 10 of 11 | `old-bug` | none |
| `security-reviewer` | 5 of 11 | six that are not security bugs | none |

CI now fails when a score is out of date. `main` has no branch protection, so a red check is seen but does not block a merge.

21 was two pull requests, as the owner decided, and both were merged on 2026-12-27: #108 (the protocol, the registry, and everything outside the guard's rules), then #109 (the guard is a plain module, with its iOS and API rules in their adapters).

22 was three pull requests, as the owner decided on 2026-12-27, and all of it is on `setup/matt-pocock-skills` since 2026-12-28. Two of the three did not get there by themselves:

1. #110, `gate-integrity/22-renames-and-splits`: the renamed words, and `cmd_review` and `cmd_doctor` in parts. Merged into the base.
2. #111, `gate-integrity/22-typed-run-state`: the typed run state. Merged into `gate-integrity/22-renames-and-splits`, 20 seconds after #110 had taken that branch to the base.
3. #112, `gate-integrity/22-short-build-skill`: the short build skill. Merged into `gate-integrity/22-typed-run-state`.

#113, from `gate-integrity/22-typed-run-state` into the base, then brought in what #111 and #112 held (merge commit `b082cc5`). **A stacked PR marked "merged" may have gone into another branch.** Ask git: `git merge-base --is-ancestor <commit> origin/setup/matt-pocock-skills`.

**The reviewers could be scored once 22 was merged.** 25 changes none of the files the scores cover. 22's first PR changed line 104 of `run-files.md`, which the code and security scores cover (28 of the 42 runs). The owner chose that because no scores existed yet. The fresh-eyes score does not cover that file.

25 is two pull requests from `gate-integrity/25-adapter-gate-files`. #114 was merged on 2026-12-28 with only the branch's first commit, `09236f8`. The follow-up, #115, was merged the same day (merge commit `ebddaac`) and has the rest: the rule that a gate file needs a real run, the faster hook, this handoff and the ticket, and it removes three empty files (`build.txt`, `checks.json`, `handoff.md`) that #114 left at the repo root by mistake.

25 (adapters name their gate files) was added on 2026-12-27. The owner kept it out of 21, which had to leave every answer of the guard as it was.

The three scoring commands, for when a score is out of date, run one after another from an up-to-date checkout of this repo (14 reviewer runs each, 42 in all):

```bash
python3 skills/build/scripts/harness.py eval --reviewer code-reviewer
python3 skills/build/scripts/harness.py eval --reviewer fresh-eyes-reviewer
python3 skills/build/scripts/harness.py eval --reviewer security-reviewer
```

**The whole diff was reviewed on 2026-12-28.** The fixes are one PR from `gate-integrity/26-review-before-main` (0.7.72): Autopilot never verifies a merged PR, the hints of the placeholders can be typed as they are, git ignores the port ledger, the README says how to get a `harness` command, and four docs match the code. A run started on 0.7.51 was continued with the new code from every step, on fakes: its Proofs stay valid, and what it then needs from the owner is in the PR into `main`.

**Merged into `main` on 2026-12-28** (#118, merge commit `5d2c15b`). It was not tried on a Mac first: the owner had no machine for it. What was never tested live is listed in the description of #118, and a real iOS design review comes first when there is a machine.

**Next batch:** none. A ticket that edits one of the three reviewers' agent files, `run-files.md` or an eval case makes scores out of date, and CI then fails until they are run again.

## What the next session can rely on

- **`skills/build/scripts/core.py`** holds git, config, `Run`, flat state, contract and intent parsing, clarify reads, worktrees, adapter lookup, `run_command` and proof reads. It imports no sibling but `run_state.py`. Every module imports it, `harness.py` included, and `harness.py` re-exports nothing: write `core.Run`, not `harness.Run`.
- **Nothing imports an entry script, and no function takes one.** `tests/test_core.py` holds both rules, and loads each module on its own to catch an import cycle. The Verifier is `verifier.py`; `harness.py` only registers it.
- **Adapter hooks take no handle.** 21 lists them all in `adapters/protocol.py`.
- **`core.git_run(cwd, *args)`** returns the finished process, for a caller that reads the exit code. `core.git(cwd, *args)` returns the text and raises. A `["git", "-C", …]` list anywhere else fails a test.
- **`verify_index.py`** holds `verify_problems`, `proofs_on_build`, the coverage rules and the waivers. **`pull_request.py`** holds `pr_body_problems`, `index_states` and `harness pr`. Both came out of `harness.py`, because `learn` and `forward_port` reached them through the handle. 08 and 09 can import them.
- **`tracker.Linear`** and **`keychain.secret(service)`** are shared by Autopilot and Tower, which subclass the client for their own queries. `keychain.store(service, value)` adds a password over stdin and never replaces one; the Verifier's key is the only thing written.
- **`run_state.State`** names every key once, with its type and the command that owns it (22; it was `core.SCRIPT_OWNED`). Add a key there when a command starts writing one. `state --set` refuses the whole call when any key is owned. 11 checked the command each owner key names: they are still the right ones, and each now asks for a token itself.
- **`--retry-blocked`** on `checks` and `prove` is new. Before 02, the documented way to retry an `ENV_BLOCKED` step was to clear its key by hand, which `--set` now refuses.
- **`core.load_adapter(name)`** and `core.adapter_problem(name)` read `adapters.REGISTRY`.
- **`Repo.force_state(key=…)`** in `tests/support.py` writes `state.yaml` directly, for a test that needs a state no command reaches.

Added by 08:

- **`verification.py`** is the store: `save(main, record)`, `load(main, ticket, head)` and `passing(…)`. A record is `~/.harness/verifications/<folder name>-<path hash>/<T>/<head>.json`, and `$HARNESS_HOME` moves it. It imports only `keychain`, so Autopilot and Tower can read it. 11's tokens and Waivers live beside it and use the same key.
- **`verifier.py`** is `harness verify`. `check_head()` returns the results and the problems; `check_claim()` puts every problem in one list before `verification.save`. `Candidate` is a `core.Run` on the PR head with no run files behind it, for an adapter hook that wants a run.
- **`base_config(main, local)`** gives the config committed on the base, starting at the remote's default branch.
- **`session.inside_run(r)`** says why a command counts as started by the run, or `''`. `owner-token` refuses by it. The process-identity helpers moved there from `harness.py`.
- **`known_red.failure_signature`** and `test_namer` moved out of `harness.py` too.
- **`core.CLAIMED`** and **`core.FINISHED_STATUSES`**: test for these, not for `"delivered"`, when the question is whether a run is over. `learn.finished_at(record)` reads the time from a state or a scorecard, old ones included.
- **`replay.py`** replays the Proofs, in the same worktree as the checks. `replay_all()` returns a row for each Proof and the problems; `body_problems()` says what the PR fails to tell the owner. The Verification keeps the rows as `proofs`, and the ids as `run_attested`.
- **`core.REPLAYS`** declares each Proof method. `verify_index.why_not_replayed(row, config, ad)` gives the reason a passed row is Run-attested, and `prove`, the index, the PR check, Review depth and the Verifier all ask it.
- **Two adapter hooks**: `serves(config, method)` and the context manager `server(r, method)`. The API adapter starts `[api] server` under the ledger key `<T>-verify`, so the run's own server is not touched. The iOS adapter starts the scenario pack's mock.
- **`Candidate.set()`** keeps values in memory, so adapter code that writes run state works on it.

Added by 10:

- **`verifier_reviews.py`** dispatches the reviewers. `review_head()` returns a row for each required reviewer, what the run has to fix, and the reviewers that failed. It is separate from `check_head()`, so 12 can run the checks and the replay without a model.
- **A reviewer's row** in the Verification keeps `covered` (the last commit it read here), its open and dismissed `findings`, and its `cost`. `verification.history(main, ticket)` gives every trusted record, the last saved at the end; the next review starts from the last row.
- **`review_rounds.read_findings()`** is the one check of a reviewer's findings. `review record` refuses a finding that breaks a rule; the Verifier takes the severity or origin that blocks. `open_cap()` and `lift_cap()` moved there from `harness.py`, and `core.insert_needs()` too.
- **State keys**: `review_returns` counts the claims sent back, `review_returned` is the head, `review_returned_at` tells one return from the next, and `review_cap_by` says the Verifier opened the cap. `state --json` shows `returned` while the run has the claim back; Autopilot tells the run once for each.
- **`core.worktree_at(…, prepare=False)`** gives the committed files alone: no copied secrets and no setup.
- **`harness verify <T> --dismiss <id> --note "…"`** is the owner's answer to a finding. It needs an Owner token since 11.
- **In tests**, `tests/fake_claude.py` stands in for the reviewer program and reads what to say from `$FAKE_CLAUDE`. `Claimed.reclaim()` makes a sent-back run claim again.
- **In tests**, a run is held by the test process, so `harness verify` refuses there. `Claimed` in `tests/test_verifier.py` hands the run to another process, drops the agent variables and puts a fake `security` on `PATH`. `fake_gh.py` now reports the pushed branch's head, not the caller's `HEAD`.

Added by 24:

- **`adapters.protocol.Gate`** is one adapter done gate, and an adapter lists its own in `gates`. A gate sets exactly one of `again` (the Verifier decides it), `attest` (listed as Run-attested) and `stays` (only `done` asks, with the reason as its text). `look` reads a running tree, once on the PR head and once on the base.
- **`recheck.py`** decides the test count, `[done] extra` and the adapter gates, and runs the check commands. `check_head()` in `verifier.py` now returns one dict of what goes into the Verification (`checks`, `proofs`, `test_count`, `extra`, `gates`) and the problems. It still needs no model, so 12 can call it.
- **`verification.approve_contract()`** and `approved_contract()` keep the owner's copy of a ticket contract, signed, under `_contracts/` in the repo's folder of the store. 23 keeps the approved config the same way.
- **`suite_count.py`** holds the I6 rules that `done` and the Verifier share.
- **`check_method(r)`** is a new adapter hook: which server a check command's `{port}` or `{mock_port}` means.
- **`Candidate`** now carries `base_sha`, the commit where the PR head left the base.

Added by 23:

- **`approval.py`** is `harness approve-config`, and what the Verifier, `bootstrap` and `doctor` ask about the approval: `approved(main)`, `missing(main)`, `differs(main)`, `warning(main, cfg)`, and since live-trial-1-fixes 03 `refusal(main, cfg)`, why no run starts in this repo (`init` and Autopilot ask it). `changes()` prints a diff safely for the owner; `approve-contract` uses it too.
- **`verification.approve_config()`** and `approved_config()` keep the signed copy at `_config.json` in the repo's folder of the store.
- **`base_config()`** returns a `Trusted` tuple. Its `differs` goes into the Verification as `config_differs`.
- **`session.inside_any_run(main)`** is `inside_run` for a command about the whole repo. The owner decided in 11 that `approve-config` and `approve-contract` need no Owner token.

Added by 11:

- **`owner_token.py`** is `harness owner-token` and what every owner verb asks. A verb runs inside `with owner_token.use(r, verb, given, now) as said:`. `given` is what the caller typed, and must match the token. `now` is what must not have changed since. A `core.Fail` or `core.Usage` in the block leaves the token unused. `owner_token.VERBS` is the list 13's guard needs.
- **Tokens** are in `_tokens/<T>/` of the repo's folder in the Verification store, signed. A `.used` file marks one spent, so a copied-back token is spent too.
- **`owner_token.question(state, verb)`** marks what the run asks now. A token for `clear` or `another-round`, and a Tower button, answer only that question.
- **`verify_index.run_waivers(r, items)`** is the one list of Waivers that count. `recheck.owner_contracts(r)` gives the contracts a live run cannot change.
- **In tests**, `Repo.owner(verb, …)` mints and applies; `Repo.token(verb, …)` only mints. Every `Repo` now has its own `$HARNESS_HOME` and a fake `security`.

Added by 13:

- **`gate_guard.py`** holds three guard rules: gate files, owner verbs and pushes to the base. The guard calls `file_problem(main, path)` for an edit and `shell_problem(main, cwd, cmd, …)` for Bash, and lends it `simple_commands` and `_command_subs`. Each returns the refusal, or `''`.
- **`GATE_FILES`** maps each gate file of a run to what writes it. Add a file there when a gate starts reading one. An adapter's own files are in `Adapter.gate_files` (25).
- **For 17**: `gate_guard` imports only `core` at the top. It loads `owner_token` when a line runs an owner verb, and `recheck` when a run edits its own config.
- **In tests**, `GuardCase` in `tests/test_gate_guard.py` has `no(cmd, *says)` and `yes(cmd)`, which go through the real hook.

Added by 12:

- **`ci.py`** is `harness ci`, what the workflow runs. It has no run folder: it calls `verifier.check_head()` with `claimed=None` and the Proofs from the PR body. It prints results only, and ends a pass with one `HARNESS-CI {…}` line.
- **`ci_pass.py`** decides whether a CI pass counts. `find()` returns the pass, or why none does; `''` means the base has no workflow. The Verification keeps the answer as `ci`: `url` and `harness`, or `why`. A row or check taken from CI has `ci: true` and no log.
- **`ci_proofs.py`** makes the hidden block. `rows()` is made twice, by `harness pr` and by the Verifier; a Proof counts as replayed only when both agree. Any gate that reads a PR body reads `strip(body)`.
- **`ci_workflow.py`** writes `.github/workflows/harness-verify.yml` from `templates/`, for `bootstrap --ci`. `on_base(r)` says whether the base has it; without it a PR body gets no block.
- **`replay.read_claims(run)`** reads a run's Proofs, and `replay_all(claims, …, done)` replays them. They were one function.
- **`verifier.committed_config()`** is the part of `base_config()` that needs no network.
- **In tests**, `WithCI` in `tests/test_ci.py` runs `harness ci` in a clone, as a runner does, and `fake_gh.py` answers `gh api` from `api` in its state: a part of the path → the answer.

Added by 14:

- **`tower.Taps`** reads Telegram: `recover()` once at the start, then `poll()`. It saves its place in `~/.harness/tower/updates.json` before it handles each update. The old `poll()` function is gone.
- **`tower.from_owner(update, chat_id)`** is the one sender check, for taps and typed questions. `handle_update` drops everything else, so a new button needs no check of its own.
- **`tower.Ask`** is a reply with buttons. A handler that needs another tap returns one.
- **A draft file** keeps `sending`, `attempt`, `asked` and `posted`. `load_draft` hides a posted one. `slack.post` may only be called after the draft is saved with `sending`.
- **`tower.surely_not_posted(error)`** says whether Slack plainly refused. Anything else is in doubt.
- Autopilot holds `autopilot.lock` too, and a second one exits 1, not 2 as Tower does.
- **In tests**, `FakeTelegram` in `tower/selftest.py` gives an update again until an offset confirms it, and `Killed` ends a call as a dead process would.

Added by 15:

- **`Pass.recover()`** settles a ticket still at claimed when a pass starts. `rec["typing"]` is saved as `False` with the claim and as `True` just before the build command is typed. No `typing` key means an older version made the claim, so nothing is known.
- **`Ledger.restarts`** keeps what the next pickup may take over after a `reset`: `unused`, `resume`, `since`. `Ledger.forget()` writes it, and `Pass.leftovers()` reads it.
- **`rec["unsure"]`** marks a ticket blocked because the command may not have arrived. When its run shows up, nothing is typed to it.
- **`Real.run_used_at()`** is the time of the run's `.lock`, which `init` and the heartbeat write. It tells a run that went on from one whose folder is only old.
- **`Linear.history_nodes()`** reads pages back to the last description edit. `descriptionUpdatedBy` is a list.
- **In tests**, `Killed` and `FakeTerminal.die_at` end a pass at the prompt, before a send or after it. `STATUSES` in `autopilot/selftest.py` is read from the source: a new Run status has to go into `CONTEXT.md`.

Added by 16:

- **`review_eval.SCORED`** is the list of reviewers that need a saved score. `eval check` reads it, and a test keeps it equal to the reviewers the Verifier starts.
- **`review_eval.limits()`**, `failed_inside()`, `GIT_READS`, `READ_ONLY` and `WRITE_OUT` moved there from `verifier_reviews.py`: both start a headless reviewer the same way. A reviewer gets a folder of its own, with a copy of everything it has to read.
- **In tests**, `test_eval.py` copies `evals/` without `scores.json`, so the committed scores change no test. `answer()` runs the command at a pseudo-terminal.

Added by 17:

- **`hooks/launch.py`** runs the hook script in its own process when `python3` is 3.11+, through the import system, so Python keeps the compiled guard. Before, all 2,000 lines of `guard.py` were compiled on every call.
- **`hooks/fast_path.py`** answers first. `nothing_to_check(raw)` is True only when the full guard would let the call through in silence; any doubt or error leaves it to `_run(raw)`. **A new guard rule that applies outside harness repos needs a test there too.** 21, which moves rules into adapters, only touches rules inside harness repos.
- **`SECRET_HINTS`** there has to cover `core.SECRET_GLOBS`; a test fails when a new glob has no hint.
- **`py311.cached()`** and `remember()` are the interpreter cache. `launch.hooks_python()` is what `doctor` prints.
- **The stale-plugin check** claims its session marker when there is nothing to say, too. Before, an up-to-date checkout ran five `git` commands on every call.
- **In tests**, `Repo.guard(…, old=True)` starts the hook on a Python that says it is 3.9. `Hook.traced()` in `tests/test_fast_path.py` gives the modules a call loaded and the programs it started. `selftest.py --jobs` shows a passing file's `HOOK TIME` lines.

Added by 21 (first PR):

- **`adapters/protocol.py`** names every hook an adapter may give, with what the core does without it. An adapter module ends with `ADAPTER = Adapter(…)`, and `core.load_adapter()` returns that, not the module. Call `ad.cleanup(r)` with no check first: a hook is always there. A new hook goes in the protocol, or the adapter fails as it loads.
- **`adapters.REGISTRY`** is the list. A third adapter is a module and a line there. `test_adapters` does that in a copy of the plugin, and fails when anything outside `adapters/` imports one by name.
- **`core.all_adapters()`** is for what holds in a repo of any stack: `core.slots()` (the placeholders), `core.excludes()`, the script-owned keys and `secret_values`. `core.server_slots(cmd)` gives the ones that stand for a server's port.
- **`secret_text.py`** has `redact_auth()` and `root_secret_files()`, which are about no stack. They were in `api.py`.
- **`trial`** is the hook for doctor's round trip: iOS holds a simulator from the pin for as long as it lasts.
- **`api.py` imports `urllib.request` inside the functions that use it.** The guard loads every adapter on every call, and a test fails when that brings in a network library, `dataclasses` or `inspect`. A new adapter has to keep a slow import inside a function too.

Added by 21 (second PR):

- **`hooks/guard_rules.py`** is the guard. `check(raw)` answers one event and returns the refusal, so a test can ask it with no process. `hooks/guard.py` keeps the fast path, imports the rules inside its protection and prints the answer.
- **`Adapter.guard`** is a `GuardRules`: `tool`, `shell`, `edit`, `reads_secret_itself`, `calls_out` and `after`. Each takes a `Call`. The guard asks every adapter about every call, so **a rule says itself where it holds**. The Tap guard holds in any repo that moves value, and `harness api` on a remote server is refused in any investigate run.
- **The order in `check_call()`** decides which refusal a call gets. Keep it when adding a rule.
- **`adapters/ios_guard.py`** has the Tap guard, shell taps, the type command, the snapshot cache and the tx arming. **`shell_words.py`** reads a shell line, for the guard and for adapters. `gate_guard` still gets its two parsers as arguments, and could import them.

Added by 22 (first PR):

- **`Run.build_fingerprint()`** was `build_id()`. The saved key `build` in checks and Proofs keeps its name.
- **`learn.read_card(path)`** reads a saved Scorecard. A key that was renamed goes in `RENAMED_KEYS`, and an older Scorecard then shows today's name. The file itself is not rewritten until something writes that Scorecard again.
- **`review_record`, `review_resolve`, `review_status`** in `harness.py` are the three actions of `harness review`.
- **`bootstrap.CHECKS`** lists doctor's checks: a name and a function that takes a `Checkup` and returns the problem or `''`. Add a check there.
- **`tests/test_vocabulary.py`** fails when a retired word comes back in code.

Added by 22 (second PR):

- **`Run.state()`** returns a `run_state.State`. `state.lane` is the value with its type, and `''`, `0`, `False` or `[]` when the file has no such key. `State.lane` is the key itself: `state.must(State.base_sha)` raises when the file lacks it, `state.saved(key, default)` gives the raw text, `State.size_added in state` asks whether it is there.
- **Families**: `state.fail("TEST_FAIL")` reads `fail_TEST_FAIL`, and `State.fail("TEST_FAIL").name` is what to write. The same for `fail_step`, `fail_free`, `known_red`, `blocked` and `blocked_item`.
- **`r.set(…)`** takes typed values: True or False for the three flags, a list for `waiting_cap` and `lane_touches`. The wrong type raises. `core.read_state(path)` and `write_state(path, state)` are for a folder that is not the current run's.
- **`core.read_flat`** is still there for the lock files and the hub's tasks, which are not run state.
- **A fourth flag or list** needs its spelling in the file declared (`Flag(yes=…, no=…)`). `review_extra` is `1` or empty, the other two are `true` or `false`.
- **`plugin_freshness` loads `argparse` only for its command line.** That pays for the new module on the guard's path; a test holds it.

Added by 22 (third PR):

- **`skills/build/SKILL.md` has a budget**: under 2,000 words, held by `tests/test_build_skill.py`. It went from 5,275 to 1,886. A new rule goes in a reference, unless every run needs it.
- **Seven new references**: `investigate.md`, `start.md`, `reviews.md`, `proving.md`, `deliver.md`, `owner.md`, `after-pr.md`. The table at the top of the skill says when to read each. The test fails when a reference has no pointer.
- **`22-where-each-rule-went.md`** beside this file lists every rule of the old skill with its new place.

Added by 25:

- **`Adapter.gate_files`** names the files an adapter's done gates read and only the harness writes, each with what writes it. The core's stay in `gate_guard.GATE_FILES`. When an adapter's gate starts reading a file that a harness command writes, add it there; `test_gate_guard` holds the list.
- **`gate_guard.adapter_file_problem()`** is asked last, for an edit and for a shell line, and only when every other rule lets the call through. So an adapter's file never changes which refusal another call gets.
- **`gate_guard._placed()`** follows each `cd` to where it holds. The core's rule tries every folder a line visits, which is why the two are separate.
- **The design reviewer** writes `reports/design-review.json`, and `harness ios design` records that into `reports/design.json`.
- **`shell_words.take_balanced()`** lost its underscore.

Added by 26:

- **`verifier.overstated()`** lists what the run called passed and is false on the PR head. The Verification keeps it as `overstated`: `kind`, `what`, `why`.
- **`replay.NotShown`** is for a Proof that does not hold here for a reason that does not make it false, such as a server that did not start. Raise it, and do not return the reason, when nobody can tell. A row that is false has `refuted`.
- **`learn.verified()`** gives the Verification a run stands on now. A later failure, an owner `fix` or a new commit ends it.
- **A Scorecard** has `evidence` (`verification`, `run` or `no PR`), `verified_head`, `run_attested`, `tests` and `overstated`. An older one has none of them, and counts as unverified.

## Choices made that the tickets left open

- The list also covers keys the spec does not name but a gate reads: the run's identity and `base_sha`, `contract`, `hub_slug` (it picks the clarify file), `pr`, `fail_*`, `known_red_*`, Size, undo and `tx_*`.
- With an unknown adapter the guard refuses every call in that repo, edits to the config included. The owner fixes the name by hand, or runs `bootstrap --adapter`. `doctor` prints the problem and exits 2.
- The session-end hook exits 2 when the harness cannot load, and 0 otherwise. ADR 0004 says why.

Added by 03–05:

- **`review_rounds.required(state)`** reads the stored Lane and raises when none is decided. `LifecycleBase.start()` in the tests runs `lane`; a test with its own setup must run it before a review.
- **`core.release_wait(r)`** ends an answered wait. An open Retry cap becomes the wait again. Use it instead of clearing the waiting keys.
- **The owner's answers**, for ticket 11's tokens: `wait clear` answers a Retry cap and any plain owner wait. `another-round` and `fix` answer the round cap. `go` and `redirect` leave a Retry cap open; `stop` drops it.
- **`Run.tree_id()`** is the git tree of the files as they are, cached like `build_id()`.
- **`flaky.unsettled(r)`** and **`flaky.nameless(run_dir)`** feed the gate `no flaky test from this run`.

Choices made in 03–05 that the tickets left open:

- 03: no separate rank key is stored. The rank comes from `lane` and `lane_reason`, and an escalation stays on record when a later call also decides full. `lane_touches` is still replaced by a second accepted call, so a full run can drop `migration` that way. No ticket covers that yet.
- 04: a round also ends when every required reviewer has covered the same number of commits, so the cap fires when reviewers never meet on one commit. In the extra round each reviewer gets one more commit. A refused `checks` or `prove` exits 3, like the cap itself. An answered Retry cap allows one try, and the count goes on.
- 05, signature: passed, skipped and total counts are normalised as well as the three the ticket names. Otherwise adding one test would break every Known-red. Failed counts stay.
- 05, tree change: a pending failure survives any change except one to the failing test's own file, and then needs the same command to pass. That pass is recorded as flaky only on the same build, or when the changes are prose that no other file names. After any other code change it counts as a fix, because nothing can tell a real fix from an unrelated edit. So an unrelated code edit can still turn a flake into a fix.
- 05, no way out: a nameless retry-pass blocks `done` for good, as a flaky test the run changed already did. Since 11, the owner can accept one with `accept-retry-pass`.

Added by 06 and 07:

- **`same_command.selection(cmd, ad)`** says what a Proof command selects. The adapter hook is `selected_tests(words)`, and `adapters/selectors.py` holds the runner table. `flaky.observe()` still keys a pending failure by the command's words; it could use this.
- **`api_calls.run(...)`** runs an `api` Proof behind a relay and returns the calls. The row keeps them as `calls`, beside the real command, so 09 can replay it. A row without a local call reads as FAIL in the index, rows from before 0.7.46 included.
- **`evidence_file()`** and `build_changed_at()` in `harness.py` decide whether an evidence file belongs to the build.
- **`pull_request.index_states(r)`** gives each item the index does not hold as a pass, for the PR body.
- **`risk.numstat()`** reads no attributes but the base's, through an empty git folder that borrows the repo's objects. 08 can use the same trick on the PR head.
- **`simple_commands(cmd)`** in the guard gives the words of every command a shell line would run. 13 can use it to spot owner verbs.

Choices made in 06 and 07 that the tickets left open:

- 06, distinctness: a config, test plan or root counts only when nothing else narrows the tests. A step that checks nothing (`true`, `echo`, `| tee`) is dropped from a chain, which reverses an older test. A script name such as `npm test` hides its runner, so it is compared by its words.
- 06, calls: any answered call to a local address counts, a 401 or 500 included, because the command's exit decides the result. A client that ignores `http_proxy` and is given the address some other way than `{port}` or the run's port written out is not seen, so its proof is refused.
- 06, evidence: "written on this build" is judged by file times: newer than every file in the tree, than the folder of a deleted file, and than any proof row from another build. A copied or touched file gets a new time, so this catches a stale file and not a forged one. That is the Verifier's.
- 06, PR body: only the word `PASS` is refused, as the handoff check already did. A FAIL item is covered too. A device item the owner has passed may say PASS.
- 07, Size: a text file the run marks `binary` or `-diff` is counted as well, since git printed no lines for it. Any added `linguist-generated` rule makes the depth `read the diff`, even when it matches nothing.
- 07, guard: it also covers curl to GitHub, GitHub MCP tools, `gh pr edit --base`, `gh alias`, moving a branch through the refs API, and the `ccr/ready_for_review` and `ccr/auto_merge` routes a cloud session has. A GitHub write whose body or address it cannot read is refused. 13 added `git push` straight to the base branch.

Choices made in 08 that the ticket left open:

- **Who may verify**: any agent session is refused, not only the run's own (`CLAUDECODE` and the two session ids), then the recorded session, then any process above the caller that holds the run. So Autopilot must not be started from an agent session; the ticket would show as blocked with that reason.
- **Team repo**: the base has no committed config, so the main checkout's file is used and the record's `config` says so. The run can edit that file. That was a real gap for team repos, and 23 closed it.
- **Which PR**: it must come from this ticket's branch (`<prefix><t>` or `hotfix/<T>`), target the base (a Hotfix targets a release branch; since 0.7.103 one that `[release] branch_template` can give), and have the head that the remote branch has.
- **Known-red**: the Verifier decides it again, by running the failed command where the PR head left the base. The run's own claim is not read.
- **Not checked yet**: a Hotfix's Forward-port PR is not verified, and no ticket has that.
- **`{sim}`** in a check command uses the simulator the run claimed. 24 gave `{port}`, `{inspector}` and `{mock_port}` servers of the Verifier's own.
- **No PR**: an investigate run that ends without one is still set to delivered by `done`; the owner's answer at the gate closes it. Autopilot never calls such a ticket delivered.
- **After a failure** 10 now decides what happens (below). The Verifier runs once per claim and head; the owner can run it again by hand.
- **After delivery** a new PR head is verified again. A merged PR goes straight to cleanup, verified or not.
- **Autopilot waits** for the Verifier, up to two hours, so one slow suite holds up the whole pass. 15 left that as it is.
- **Retro** counts finished runs, claimed or delivered. Otherwise a hand-started run that nobody verified would vanish from it.
- **No Keychain** (Linux, CI): the key is `verifications/key`, mode 0600.

Choices made in 09 that the ticket left open:

- **What a replay shows**: the command passes on the PR head. The run chose the command, so `python3 -c "print('Ran 3 tests')"` or `pytest || true` still passes. Judging whether it tests the item is for the Verifier's reviewers. A command made only of steps like `echo` and `true` is refused, and so are two items on one command.
- **`sim` is Run-attested**, which the spec does not say. Its simulator holds the build the run installed, so a replay would answer for the run.
- **A command through `harness` is a live probe**, `harness api probe` and `harness api e2e` included: it reads the run's folder and calls the run's server. An API repo that proves its items that way gets Run-attested items. `curl` against `{port}` replays.
- **`api` on the generic adapter is Run-attested**, because the Verifier has no server to call there.
- **`replay` in a Proof row** is the command with placeholders. `cmd` has the run's port and path written in. Both are put through `template()` again before a replay, so an older row works too.
- **`Bearer $TOKEN` is no longer scrubbed**: it is a variable's name. A secret's value still is, and such a command is Run-attested. The variable has to be set where the Verifier runs; the failure says when it is not.
- **A device result** from `harness owner … device-result` is Run-attested as well. Since 11 it needs an Owner token, but the result is kept in the run's folder, so the Verifier still cannot vouch for it.
- **Not verified** items are listed and do not fail. The Verifier does not check a Waiver.
- **A Reproduction** is replayed on the PR head only. That it failed on the deployed ref is still the run's word.
- **Server start runs `[api] migrate`**, as a run's own start does, on whatever local database the copied config names.

Decided by the owner for 10:

- **A run's rejection counts for nothing** in a Verification, and the Verifier's reviewers are not shown it. Only the owner dismisses what they file.
- **The Verifier follows the run's Lane.** A known gap: the Lane comes from what the run declared, so a run that understates it gets the fresh-eyes reviewer alone. Security is decided again from the PR's diff with the base's globs, and from the Risk areas the run declared.
- **A later head** is read from the commit the reviewer last covered, and its open findings are checked. A rebase means the whole diff.

Choices made in 10 that the ticket left open:

- **What goes back to the run**: every failure the run can fix, a failed check, a Proof or the PR body included, because story 34 says a failed Verification. A reviewer that crashed, and a PR that is not the ticket's, stay `claimed-done` and blocked, with no round counted.
- **The count**: each return adds one to the run's own rounds. A run that needed two rounds itself waits on the owner at the first return. `another-round` allows one more claim, and a failure of that one asks again.
- **An open finding stays open** until its reviewer names it under `fixed`. A clean output that does not name it closes nothing.
- **The same head is not reviewed twice**, except by a reviewer that failed. So running `harness verify` again after a dismissal costs no tokens, and the checks do run again.
- **The reviewers run even when a check failed**, so the run gets everything in one return.
- **The intent and the contract** are the run's copies, as the ticket says. The learned review checks come from the base. A Team repo commits none, so there they come from the main checkout, which the run can edit: the same gap its config had. 23 did not cover it: its ticket is about the config alone, so this is still open and no ticket has it.
- **What a reviewer may do**: read the worktree, run a short list of git commands there, and write in its own folder. It starts outside the PR's tree, so nothing there configures it. The owner's own user settings do load. This limits an honest reviewer that is misled; it is not a sandbox.
- **A run whose window is gone** stays blocked and is told when the window is back. Restarting it is not covered, by 15 either.
- **Not exercised live.** The flags were checked against Claude Code 2.1.358 with no login. The first real Verification shows whether the permission rules let a reviewer do its work: read `reviews/<n>-<kind>/reviewer.log` in the Verification's folder.

Decided by the owner for 24:

- **The contract** the Verifier reads `## Removed tests` from is a signed copy in the Verification store, or the one committed on the base. Never the hub's folder, which a run can edit.

Choices made in 24 that the ticket left open:

- **`## Breaking changes`** is read from the same two copies.
- **Two contracts never add up**: one of them has to cover the whole drop.
- **Every Verification runs the tests twice**, on the PR head and where it left the base, so it takes longer than before.
- **A Hotfix** is counted and diffed from where it left the default base, not from its release branch, because a run could push that branch. Changed in 0.7.103: it is measured from the release branch, when `[release] branch_template` can give its name (ADR 0007).
- **The contract diff** compares two servers, not documents in git. With `[api] contract_base`, only a break that also breaks the released API counts, whether or not the run passed `--attribute`. When that document cannot be read, every break counts.
- **`[ios] check_mock`** is a new config key: the scenario a `{mock_port}` check command means. Without it, the base's only pack is used.
- **A design review** is Run-attested only when the run's record says MATCH for the PR head. Otherwise the gate fails.
- **An investigate run** writes its own contract, so its removals and breaks need `harness approve-contract` even after the owner said go.
- **Known limits.** The count is what the command prints, so a test that prints `Ran 99 tests` raises it; that is for the reviewers. The PR head's server starts before the base's, on the same local database, so `[api] migrate` runs for the older code last. The Verifier's reviewers still read the run's copy of the contract, as 10 decided.

Choices made in 23 that the ticket left open:

- **Nothing approved** stops the Verifier before it checks anything: no Verification is stored, no round is counted, and the claim stays `claimed-done`. The message is one line, because Autopilot shows only the last one. Autopilot does not try again by itself: the owner approves, then runs `harness verify <T>`.
- **Only the default branch counts without an approval.** A base that only the main checkout's config names is no longer looked at, because a run can push a branch with an easy config and name it. So a repo that commits its config on another branch, and has none on the default one, needs one approval. After that, the approved copy names the base and the remote, and a config committed there wins.
- **A changed main checkout config** does not fail Verification. It is printed as `DIFFERS` and kept as `config_differs`.
- **`doctor` warns and does not fail**, because the agent that runs `harness-init` cannot approve. It stays silent for a config that is on the remote's base. (Until live-trial-1-fixes 03 it was silent for the solo policy and for any config git tracks.)
- **Any edit counts as a difference**, a comment included: the text is compared, not the values.
- **Known limits.** A run that hides its environment and its parent process can still approve, as with `approve-contract`. The remote's URL is in `.git/config`, which a run can edit, and it decides what "the base" is, for Solo repos too. The files a config names in the main checkout (`[worktree] copy`, iOS mock packs, learned review checks) are not part of the approved copy.

Decided by the owner for 11: see the ticket (no token for the two approvals; the owner mints and the run applies; `redirect`, `stop` and `device-result` too; two Tower buttons).

Choices made in 11 that the ticket left open:

- **A Waiver in a contract** counts only from a contract on the base or the approved copy. Autopilot approves a ticket's text at pickup, so a Waiver written in the ticket still works. One recorded with a token ends when the item's text changes.
- **`go` is for one text**: a Diagnosis or contract edited after the token was minted needs a new one. Minting a `stop` takes back an unused `go`.
- **`lane quick`** lets the consequence test lower the Lane; it does not overrule the test. A call that still says full keeps the token.
- **A wait on the hub** (`wait clarify`) is not the owner's, so clearing it needs no token.
- **Autopilot tells the run** after a tap, with `--answered`, but only when its window is idle. Without that, a tap would leave the run parked and shown as running.
- **A tap on an answer** counts only from a sender whose id is `chat_id`, so not in a group chat. 14 checks the sender for every tap.
- **`accept-retry-pass`** takes the oldest open row of that command and build.
- **Known limits.** A run that hides its environment and its parent can still mint, as with the approvals (ADR 0007). A run can also edit its own state file or `verify/flaky.jsonl` by hand; the guard refuses the common ways since 13. The Verifier does not check a Waiver or an accepted retry-pass. A Forward-port conflict wait still ends when the run resolves it, with no token. A question Tower asked before is not sent again if its text is the same.

Decided by the owner for 13: see the ticket (the config in the run's worktree, and only when an owner's contract lists it; an owner verb waits for its token).

Choices made in 13 that the ticket left open:

- **When**: gate files, owner verbs and approvals are refused at any time in a harness repo. The main checkout's config and a push to the base are refused only while a run is active, and then for every session in the repo, as main-tree edits already were.
- **Any session**: the guard cannot tell the run's session from another agent's in the same repo. The owner's own editor and terminal are not affected.
- **Which bases**: `[repo] base`, and the `base` and `release_branch` of each active run. A push in another repo, such as the hub, is left alone.
- **A run's config edit changes nothing for that run**: `checks` and `done` read the main checkout's copy, and the Verifier reads the base's. The new config counts after the merge, so nothing has tried it before then.
- **A heredoc** is read as text unless a shell runs it, so a handoff may spell out `harness owner-token …`.
- **A path it cannot read** (`$X/verify/checks.json`) is refused when its end is a gate file's name.
- **Known limits.** A script or `python3 -c` that opens a gate file is not seen, nor is `find -delete` or `git checkout -- <config>`. `bootstrap --set` still changes the main checkout's config during a run, because it is one of the harness's own commands. `lane quick` on a full Lane is left to the CLI, which asks for the token itself. The Verifier trusts none of these files.

Decided by the owner for 12: see the ticket (no workflow for a Team repo; the rows in a hidden block of the PR body; a pass counts only with the base's own workflow).

Choices made in 12 that the ticket left open:

- **The Verifier waits** up to 30 minutes for a CI run that is going (`$HARNESS_CI_WAIT`, in seconds), because Autopilot starts it right after the PR is opened. It waits a minute for one to start.
- **Red CI fails nothing by itself.** The Verifier then runs everything, and its answer counts. CI has no copied files, no approved contract and no secrets, so it can be red where the Verifier passes.
- **Only the newest run on the head counts.** A newer one that failed, was cancelled or goes on hides an older pass.
- **Another base ends it**: a PR whose base was ever changed, or a second PR from the same branch onto another base, never gets a CI pass. GitHub's `pull_requests` on a run is empty once the PR is closed, so it cannot say which base a run used.
- **A static Proof is always read again by the Verifier.** The block names the lines, and not what the run read there. It costs no command.
- **Only GitHub-hosted runners count**, because anyone with admin rights in the repo can add another runner.
- **Which PRs run it**: branches with the run prefix or `hotfix/`, not a Forward-port. A Hotfix onto a release branch gets the check, and its pass does not count, since that PR does not target the base.
- **A failed step's output is not shown**, nor most reasons. A failure in CI has to be repeated on a machine.
- **The pin moves by hand**: `bootstrap --ci` again, then a commit to the base. `doctor` does not say when it is behind.
- **iOS** is offered only without `{sim}` in the check commands.
- **Known limits.** The PR's code runs in the CI job and could tamper with it, as it can on the owner's machine (ADR 0007). The secret filter goes by shape, by names and by the values it knows, so a short secret under an ordinary name can get through. Commands in the block are public on a public repo.
- **Not exercised live.** No repo has the workflow yet. The calls to GitHub were checked by hand against a real run of this repo's own CI.

Decided by the owner for 14: see the ticket (private chat only; ask after a crash in Send; late taps count, and a late Send is asked again).

Choices made in 14 that the ticket left open:

- **A second Tower** is refused in shadow mode too, because both write the same `seen.log` and drafts.
- **A typed question** needs the owner as sender as well.
- **A timeout or a lost answer** from Slack is treated like a crash: Tower asks. So are Slack's own unsure errors, such as `fatal_error`.
- **A crash in any other tap** drops that tap. Tower says so at the next start, and the owner taps again.
- **"Off"** is the first poll after a start, or a gap of 15 minutes past the poll interval, because a sleeping Mac is as good as off. Telegram does not say when a tap was made.
- **`Send again`** names the attempt it is about, so two taps on it post once. It is asked again when it is late, as Send is.
- **A saved place** older than two days is not used. Telegram keeps updates for a day, and may count from any number after a quiet week.
- **Known limits.** With `run --once` every tap is late, so Send never posts; it needs the running loop. The lock is per `$HARNESS_HOME`, so a Tower on another machine with the same bot is not seen. Another bot needs `updates.json` deleted. Two drafts for one Slack message (a crash between the draft and the notice can make them) are two Sends.
- **Not exercised live.** No real Telegram or Slack was called.

Decided by the owner for 15: see the ticket (release a claim that started nothing; tell the owner only when unsure; failed and lost wait for a `reset` that really restarts; Autopilot has run against live Linear).

Choices made in 15 that the ticket left open:

- **No age check** for a claim that surely started nothing. The pass holds the lock, so whoever made the claim is dead. Only the unsure case waits, 10 minutes from the claim.
- **A dead window after the command was typed** is lost, not released, so its output stays for the owner.
- **A lost run keeps its contract.** `init` does not read a new one on a resume, so the pickup neither writes nor approves one. An edit made since then needs `approve-contract`.
- **`reset` still adopts** a ticket somebody works on: a busy window, an idle one that was typed into, a run used since the failed start, or a finished run.
- **A grouped edit** by several people is refused, because Linear does not say who came last.
- **Known limits.** A claim whose repo is no longer in `config.toml` stays claimed. A claim sent back to a window that is gone is still blocked, and `reset` adopts it. A ticket that `reset` turned into adopted before 0.7.62 stays adopted. `candidates()` reads one page of 50 assigned issues, so a longer list is cut; no ticket has that yet. An error from Linear in a pickup still ends the loop.
- **Not exercised live.** The new queries were checked against Linear's published schema, not against Linear.

Decided by the owner for 16: see the ticket (the PR waits for the scores; CI asks for them once the file exists; no terminal means refuse; the permission flags are fixed here).

Choices made in 16 that the ticket left open:

- **Every scoring run asks**, one with `--case` included. No answer counts as no.
- **`eval --reviewer`** takes only the three scored reviewers. Another name used to end in a crash or a score that nothing reads.
- **A failed reviewer's error names its log**, `reviewer.log` in its temp folder.
- **Some scores but not all** is red in CI, so commit the file after the third command.
- **Known limits.** One case that fails throws away the finished cases of that command. The commands share one file, so they must not run at the same time. An eval reviewer has no time limit.
- **Not exercised live.** The scoring run was tested with a fake reviewer only.

Decided by the owner for 17: see the ticket (modules fail CI and time does not; the cache in `~/.harness`, checked against PATH; `python3` first; one stale-plugin check per session everywhere).

Choices made in 17 that the ticket left open:

- **A Grep of a folder** starts one `git` on the fast path, to see whether the folder holds a secret file. Outside a git repo it goes to the full guard.
- **Doubt goes to the full guard**: a harness repo anywhere above the folder, a `GIT_…DIR` variable, a Tower session, a call with no session id, or a word such as `my.keyboard` that contains a secret's ending.
- **A `python3` that is a wrapper** (pyenv) can change version without its file changing. When the cached one turns out too old, the launcher looks again.
- **A harness repo** still loads the harness and every adapter on every call. The owner kept that in 21, so that a broken adapter never goes unnoticed.
- **Known limits.** A run that can write to a folder on PATH, or to the plugin, can still replace the guard, as before. A secret name split by a backslash and a new line (`source .e\⏎nv`) passes the full guard; it did before 17 as well, and no ticket has it.
- **Not exercised live.** No real Claude Code session ran with the new hook, nor a Mac.

Decided by the owner for 21: see the ticket (two PRs; a line in the plugin's registry; the guard and session end load every adapter; adapter gate files are ticket 25).

Choices made in 21 that the ticket left open:

- **A placeholder, an excluded path or an owned key of one stack holds in every repo**, as before. A generic repo's command with `{sim}` in it is refused with the command that sets it, not run.
- **`detect --adapter <unknown>`** now says `unknown adapter 'x' (one of …)`, as the config does. It said `no adapter named x`.
- **"Port rules" in the ticket** are the placeholders with a port and the rule against `harness api` on a remote server. The guard had no other rule about ports.
- **How the second PR was checked.** The old and the new guard answered the same calls from the same state: every call of the test suite through the real hook (820), and about 40,000 more in one process, recorded ones in repos of all three adapters and random taps, screens and shell lines. Exit code, output and files were equal. The one difference was a server both session-end hooks were asked to stop: the first had already stopped it.
- **Median hook time**, base → 21, in the cloud workspace: 102 → 88 ms in a harness repo (much the same for all three adapters), 31 → 29 ms outside one.
- **Not exercised live.** No real Claude Code session ran with the new guard, nor a Mac, a real simulator or the real UI driver.
- **The keys in `inspect`** stay `ios_markers` and `api_markers`: `<name>_markers` for each adapter that has the hook.

Decided by the owner for 22: three PRs (renames, state, skill); change line 104 and score afterwards; new Scorecards carry only the new key, and old ones are read; only what every run needs stays in the skill.

Choices made in 22 that the ticket left open:

- **"Verdict" stays** in the design reviewer's JSON and in `eval`: the ticket names only Tower, and the first is a saved format.
- **Old plans and blueprints** in `docs/` keep the old words. They are dated records.
- **How the first two PRs were checked.** 4,886 calls of the test suite, 687 of them through the real hook, ran with the old code (`21cb19b`) and the new code from a copy of the same files: exit code, output and every file written were equal, apart from the renamed words, line 104, times and line numbers. 20,000 generated state files, with missing, empty and broken values, gave the same 31 answers. The guard gave the same answer 23,040 times (480 recorded calls, 48 run states, all three adapters).
- **Not in that comparison**: 730 calls in iOS and API repos that start or stop a server or a simulator. The suite covers them with the new code.
- **Median hook time**, base → 22, in the cloud workspace: 59.7 → 58.7 ms in a harness repo, 19.5 → 19.5 ms outside one.
- **Moved rules keep their old text.** A rule that every run needs is shorter in the skill and whole in the reference, so 25 rules are in both. Change both when such a rule changes.
- **Not exercised live.** No real run has followed the short skill. The first one shows whether a run opens the right reference at the right time: look for a round cap, a flaky test or an Owner token that was handled without it.
- **A state file with no `status` or `pr` at all** would print an empty value where it printed `None`. `init` has always written both.

Decided by the owner for 25: see the ticket (three files; every adapter's files in every harness repo; a false MATCH is a known limit).

Choices made in 25 that the ticket left open:

- **A path that starts with a variable the guard cannot read** (`$OUT/reports/design.json`) passes, because it may be an ordinary file. The core's files are refused there. It is refused when the rest names a run of this repo: `$ROOT/task/ABC-1/reports/design.json`.
- **A deleted folder** counts when it holds one of the files now. A folder under `task/` with no `state.yaml` is no run, so its files are ordinary.
- **How it was checked.** The old guard (`b082cc5`) and the new one answered the same calls from the same files. 834 calls of the test suite through the real hook: 786 equal in exit code, output and files, 48 newly refused, all of them writes to the three files. The same calls in one process, in repos of all three adapters and in four run states: 16,848 answers, 16,128 equal, 720 newly refused. 3,000 generated shell lines: all 329 old refusals word for word the same, 265 newly refused. Each of those was then run in a scratch repo: 240 changed a gate file or named one in a command that failed, and in the other 25 bash never got to the write. The stale-plugin warning names the checkout's branch, so that name was left out of the comparison.
- **Median hook time**, base → 25, in the cloud workspace, 200 pairs each: 77.9 → 77.1 ms for `ls` in a harness repo, 79.4 → 79.1 ms for a line that writes, 76.7 → 76.2 ms for an edit, 26.2 → 26.1 ms outside one. The new rule cost 0.1 to 0.2 ms, so `gate_guard` now compiles its patterns only when a line needs them. The workspace was slower than for 22, so compare within the pairs only.
- **Known limits.** A run can still write a false MATCH to another file and record it with `harness ios design`: the owner accepted that, and the Verifier lists a design review as Run-attested. As for the core's files, a script that opens the file is not seen, nor is a copied folder that brings one along (`cp -r x task/ABC-1/verify`), nor a name that is only in a loop variable. A write after `cd x ||`, for when that `cd` fails, is read as being in `x`.
- **`run-files.md`** still names only `GATE_FILES`. It was left alone because the reviewer scores cover it.
- **Not exercised live.** No real design reviewer, simulator, Mac or Claude Code session ran with it.

Choices made in 26 that the ticket left open:

- **A head somebody else pushed** is never an Overstatement: the run's worktree is at another commit, so it claimed nothing about that one.
- **What may be the machine's fault is left out**: a server that did not start, a variable that is not set, or a log that says `ENV_BLOCKED`, `ENV_FLAKY` or `UNVERIFIABLE`.
- **A second Verification of the same head replaces the first**, its Overstatements too. One on an earlier head stays.
- **An Overstatement does not bring a run back into the next retro**, as an owner's escape does.
- **Known limits.** A check that is flaky, or that the owner added to the base after the run's `done`, counts as an Overstatement when it fails. The reviews, rejections and round count in a Scorecard are still the run's.
- **Not exercised live.**

Choices made in 20 that the ticket left open:

- `hub.py` is an entry script too, and `spec.py` took it as an argument. The parts they share are now `hub_tasks.py`.
- The guard and the session-end hook import `core`, not `harness.py`. A broken `harness.py` therefore no longer makes the guard refuse every call; a broken `core`, `probes` or adapter, of any stack, still does. The session-end hook still exits 2 when any adapter cannot load (ADR 0004). It saves almost no time (172 modules loaded against 180), because `probes` still brings in most siblings. 17 made the calls outside a harness repo fast.
- With no `security` tool (Linux, CI), Autopilot's Linear client now has an empty key and Linear refuses the call. Before, it crashed on the missing program. Tower's Slack lookup already behaved this way.
- `risk.py` still runs its own `git` for the empty git folder, and `hub.py` its `git init`: neither is a `git -C` call.

## Tests

- `python3 selftest.py --jobs 3` takes 9 to 13 minutes on two cores. `python3 selftest.py test_guard` runs one file.
- Last run (2026-12-27, with the third PR of 22): 1292 tests, all green in CI.
- **The fake API server no longer outlives the suite.** On a stop signal it called `server.shutdown()`, which waits for a loop it never runs, so only `kill -9` ended it. `test_resume_reclaims_same_port` left one running, and about 90 API tests of the next run then failed on its port. The server now exits, and that test stops it. The same fault made `test_gc_reaps_gone_root_and_stops_orphan` fail in the cloud workspace: the harness had to use `SIGKILL` and looked before process 1 had cleared the dead process.
- If about 90 API tests fail at once with `did not come up on port 20000`, a server from an older checkout may still be there: `pgrep -af fake_api_server`, then `kill -9` those pids.
- Median hook time with 17, before and after: 163 → 28 ms outside a harness repo and 165 → 95 ms in one, on a quiet cloud workspace with `python3` 3.13. With `python3` 3.10 and the cache: 158 → 39 and 159 → 106. CI printed 28.9 and 88.7 ms, beside three other test files; nothing measured CI before 17.
- `test_entry_launcher` needs a Python older than 3.11. `uv python install 3.10` puts one in `~/.local/bin`; add that folder to `PATH`.
- `test_scenario_pack_serves_logs_and_stops` in `test_ios` was flaky until 08: the iOS mock answered before it wrote its log line. It now logs first.
- `test_verifier` failed once in CI with `did not come up on port 8801`: two test files ran at once, and both repos' ledgers picked the same free port. A start that loses a port it had just picked now takes the next one (0.7.55). That still let a start take another repo's server for its own, when that server answered first; 24's tests showed it. A start now holds a lock on its port, in `/tmp/harness-ports-<uid>`, until its server is healthy (0.7.56). The suite also gives each test file a port range of its own (`job_env` in `selftest.py`), because a test that stops its server on purpose could lose the port to another file. A port the run already had is still reported as a failure.
- `test_plugin_freshness` fails until the version is bumped, so bump before the full run.

## Per ticket

Tick its boxes, set `**Status:** done`, bump the patch version in `.claude-plugin/plugin.json`, and commit. Ticket 16's baseline scoring is the owner's step, because it spends tokens.
