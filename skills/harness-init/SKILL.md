---
name: harness-init
description: Bootstrap a repo for /harness:build runs — detect its commands, write .harness/config.toml, secret deny rules, excludes, review checks, then prove it with doctor. Usage — /harness:harness-init (from the repo's main checkout)
disable-model-invocation: true
---

# Harness init

**Goal:** this repo passes `harness doctor --full`, and the owner was asked only the things no file can tell you.

`harness` means `python3 "<base directory of the build skill>/scripts/harness.py"`. The build skill sits next to this one, at `../build`. Run every command from the repo's **main checkout**.

1. **Gather facts.** Run `harness inspect`, then read the guides it lists and every CI workflow file. CI is the truth about which commands the team actually runs. The detected commands are only a first guess.
2. **Settle everything a file can settle.** Your goal is the most specific correct value for each of these, decided without asking:
   - **adapter:** `ios` when `ios_markers` lists an Xcode project or workspace; `api` when `api_markers` is non-empty and the repo is not iOS; otherwise `generic`. For iOS, run `harness detect --adapter ios`: it reads the schemes, the test plan, SwiftLint/SwiftFormat and the package setup. For API, run `harness detect --adapter api`, then set `[api] server` to the per-run dev command with a `{port}` placeholder.
   - **base:** from `inspect`.
   - **commands:**
     - `setup` installs dependencies in a fresh worktree, from the lockfile (`pnpm install --frozen-lockfile`, `uv sync`, `bundle install`…).
     - `typecheck`, `lint` and `test` are the commands CI runs. `test` must print a count that `tests_ran_regex` captures.
     - `{files}` marks where a focused run's file list goes, when the runner accepts files.
   - **copy:** the untracked files a worktree needs to build, such as `untracked_secret_files` and any git-ignored config the guides mention. They're copied by script, never read.
3. **Ask the owner once**, as one message. Each question is self-contained and puts your recommendation first:
   - **Team or solo repo?** Recommend team when `authors > 1` or the remote belongs to an organization.
     - Team: harness files stay git-excluded and backed up.
     - Solo: they're committed.
   - **Does this app move money or other irreversible value?** Ask only when `money_count > 0` or the adapter is `ios`, and cite two or three of the `money_files`. "Yes" turns on the iOS tap guard.
   - **3–5 real bugs this repo shipped before** (optional). These seed the review checks.
   - **Sensitive paths** (optional). Recommend no extra globs when the built-in list already covers CI workflows, Dockerfiles, migrations, auth, login, Fastfile and entitlements. Otherwise recommend the extra globs. They are written as `[review] sensitive` and are added to that list; they cannot remove a built-in glob. `doctor` warns when one matches no tracked file.
   - **Docs that move with the code?** Ask only when `docs_watch` in `inspect` has a rule the config does not have yet, or the owner names one. Show each rule as `<code glob>` → `<doc>`, and say what it does: a run that changes a matching file has to change that doc too, or say in the PR why not. Read the doc first and leave out a rule whose doc is not about that code. Write only the rules the owner agrees to. Without a clear yes, write none.
   - **Run the Verifier's checks in CI?** Offer this only for a solo repo, or a team repo whose `.harness/config.toml` is committed on the base, on GitHub, and only when no check command uses `{sim}`. It adds `.github/workflows/harness-verify.yml`: on each PR a run opens, GitHub runs the checks and replays the Proofs, with no secret. Say what it costs: the PR body then carries the Proof commands in a hidden block that anyone who can read the PR can read, and it uses Actions minutes. Recommend yes when the checks need no secret and no copied file. Without a clear yes, write nothing.
   - **Production investigation?** (optional; ask on first setup only, when `inspect` shows no config, or when the owner asks.) These feed `/harness:build --investigate`, and skipping all of them is fine:
     - **Deployed ref:** a command whose last output line is the tag, branch or sha in production. Without one, the owner passes `--deployed <ref>`.
     - **Release branch:** the template a Hotfix PR targets, from `{ref}`, `{version}`, `{major}`, `{minor}` of the deployed ref's name (`release/{major}.{minor}`). Without one, the run asks, and the Verifier refuses the Hotfix.
     - **Probes:** read-only production reads, each a script that holds its own key. Offer the adapter's suggestion from `harness detect` (crash reports for iOS, logs for API; none for generic). Declare only a script that exists or that the owner says they will write; never ask for or write a key.
4. **Write.**
   ```
   harness bootstrap --policy <team|solo> --adapter <a> --money <yes|no> --base <b> --copy <files…> --set commands.setup="…" commands.typecheck="…" commands.lint="…" commands.test="…" commands.tests_ran_regex="…"
   ```
   For what the owner gave for production investigation, add to `--set`: `release.deployed_ref_cmd="…" release.branch_template="…" probes.<name>="<script> {query}"`. The command runs without a shell. `--set probes.<name>=` removes one.
   For each docs rule the owner agreed to, add `"docs.watch.<glob>=<doc path>"` to `--set`, in quotes so the shell leaves the glob alone. Write both paths as `git ls-files` prints them. `"docs.watch.<glob>="` removes one. The rules already in the config stay.
   Only when the owner said yes to CI, add `--ci`. It pins this harness by commit; when it says that commit cannot be used, pass `--ci <owner>/<repo>@<commit>`. Then open the workflow and add, where its comment says so, the steps from the repo's own CI that install its tools (Node, pnpm, uv…). Copy no `secrets.` value and no step that uses one. Running `--ci` again moves the pin and keeps those steps.
   Then turn each bug the owner gave into one check, appended to `.harness/review-checks.md`:
   ```
   ### RC-<n> <short name>
   Trigger: <the diff shape that brings it into play, e.g. "a new endpoint that writes to the DB">
   Check: <one or two sentences: what must be true>
   ```
   - **iOS only:**
     - Register the pinned UI driver for this repo: `claude mcp add --scope local mobilebuildmcp -- npx -y mobilebuildmcp@<pinned version from doctor> mcp`. This is part of the owner's yes to `/harness:harness-init`.
     - When the app reads a base-URL override, set `--set ios.mock_launch_args="<the app's override flag> http://127.0.0.1:{mock_port}"`.
     - When `ROOT/docs/navigation-*.md` doesn't exist, say in the report that nav docs pay off on every UI run.
5. **Prove it.** Run `harness doctor --full` once, at setup. That is the round trip: it resolves `{sim}` from the simulator pin and runs the tests on base. Plain `harness doctor` stays fast and does not repeat it. For each FAIL you can fix by changing config (a wrong command, a missing copy file, a regex that captures nothing, a docs rule whose glob or doc is not on the base), re-run `bootstrap` with the corrected `--set`. Run `harness doctor --full` again when the failing check was the round trip; a regex fix shows up on plain `doctor`. A FAIL that needs the owner, such as a probe script not written yet, a missing tool, `gh auth login` or a red test suite on base, goes in the report.
6. **Secure it.**
   - Team repo: run `harness backup` and report the snapshot path. When the repo is linked to a hub, that path is the hub's `backups/<repo>/<date>/`; the snapshot is committed there and pushed when the hub has a remote. Otherwise it stays under `~/.harness/backups`.
     The Verifier uses only a config the owner approved, because every run can edit this one. You cannot approve it: the command refuses inside an agent session. When `doctor` prints `WARN approved config`, make this an owner step under "Needs you", after the last config change: read `.harness/config.toml`, then run `python3 "<absolute path of the build skill>/scripts/harness.py" approve-config` from their own terminal in this repo. It prints what changed since the last approval. No run starts here while nothing is approved.
   - Solo repo: list the files the owner should commit (`.harness/`, `.claude/settings.json`, and the CI workflow when they asked for it: it starts to count once it is on the base). Committing them is the owner's call. Until the config is on the base, `bootstrap` prints `UNCOMMITTED`, `doctor` prints `WARN committed config`, and no run starts here: make it an owner step under "Needs you", to commit and push them.
7. **Report** with this box:
   ```
   **Read this**
   What: adapter, policy, commands (one line each)
   Doctor: OK | n FAIL
   Needs you: numbered owner steps from doctor, or "Nothing needs you. /harness:build is ready."
   ```

Re-running `/harness:harness-init` is safe. Bootstrap merges into the existing config and deny rules, and keeps the review checks and the docs rules.
