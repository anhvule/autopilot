# Agent Harness Kit

`harness`: a reusable Claude Code plugin that turns one ticket into one proven draft PR, coordinated by an optional planning hub. Distilled from the three blueprint documents in this folder.

## Planning

**Hub**:
The optional planning repo, used when a project spans several repos, that owns specs, decisions, ticket contracts and answers to parked questions. It never builds tickets.
_Avoid_: mission control, mc, orchestrator

**Repo registry**:
The hub's table of repos (path, role, guides, base, quirks), read before working in any of them.
_Avoid_: config.md, repo list

**Task**:
One unit of hub work (an answer, investigation, design, spec or small change), kept in its own folder and resumed from disk.
_Avoid_: job, project

**Ticket**:
One deliverable sized for exactly one run and one PR, identified by a string id from any tracker or a local contract file.
_Avoid_: issue, story

**Ticket contract**:
The file that defines a ticket's goal, acceptance items, backend reality, verify methods and scope, complete enough that a run needs to ask nobody.
_Avoid_: spec, ticket description

**Approved contract**:
The copy of a ticket contract the Verifier reads removed tests and declared breaks from: signed into the Verification store by Autopilot at pickup, or by the owner with `harness approve-contract`. A contract committed on the base counts as well. The run's own copy never does.
_Avoid_: signed ticket, contract snapshot

**Approved config**:
The copy of a Team repo's harness config the Verifier checks with: signed into the Verification store by the owner with `harness approve-config`, outside any run. A config committed on the base wins over it. A Team repo with neither starts no run. A Solo repo needs none, and one does not stand in for its commit. The main checkout's own file is only compared with it, never used.
_Avoid_: config backup, config snapshot

**Gate file**:
A file in the run folder that a gate reads and only a harness command writes: the state file, the review records, the Proof rows, the checks result, the others in `gate_guard.GATE_FILES`, and those each adapter names in `gate_files` (the design review's result, the contract diff, the last recording). The guard refuses a hand edit of one. That stops a fallible run; the Verifier does not trust these files either way.
_Avoid_: evidence file, protected file

**Wave**:
A group of tickets that can run in parallel on disjoint files. A ticket depends only on tickets in earlier waves.

**Milestone**:
A sequential group of tickets in a plan, finished before the next group starts. A milestone may hold several waves.
_Avoid_: phase, stage

**Decision**:
A sourced, append-only record of a settled fork, which later tickets inherit.

**Repo map**:
The list of repos a spec touches, each tagged as reference (already ships the behavior), backend (serves the data) or client (where tickets land).

**Probe**:
A capture of a real upstream payload, taken by a script that holds the key itself, and stored as citable evidence for a spec or a Diagnosis. For a Diagnosis it is a `[probes]` script run by `harness probe`, scrubbed before it is stored.

**Probe cap**:
The limit on Probe calls and their output in phase 0. A Try of the first three ways counts against it too. Hitting it sets the Verdict to cannot-reproduce until the owner redirects.

**Cold read**:
A review in which an agent reads a ticket contract exactly as the builder will, and lists only the questions it would have to ask.

**Break-it pass**:
A hub review in which one critic reads a ticket contract twice, once as the owner and once as a partner team, and records findings that each need a disposition before the contract can be READY.
_Avoid_: red team, critique

**Disposition**:
The recorded outcome of one break-it finding: fixed, asked, rejected with reason, or handed.

**Clarify file**:
The per-ticket file through which a run parks questions for the hub; the only place a run may write in the hub. Without a hub it is in the run folder.
_Avoid_: inbox, questions file

**Blocking question**:
A question in the Clarify file that the run cannot go on without: a fork that changes meaning and that no source settles. In a run Autopilot started it is an owner wait, with a hub too: `status --json` shows its text and choices as `blocking_question`, the field that also shows the choice about a Forward-port, and only an Owner token or the Owner channel closes it. An earlier answer of the owner that fits is the first choice, marked with where they said it; it never answers by itself. One question is asked at a time, and one asked during another wait follows it. In a run the owner drives, the run records their answer. `done` refuses while one is open.
_Avoid_: clarification, blocker

## Building

**Build harness**:
The machinery that executes runs in one repo: the shared core skills plus that repo's stack adapter and config.
_Avoid_: pipeline, bot

**Run**:
One execution of the build harness on one ticket, or on one Incident whose Diagnosis becomes that ticket, in its own worktree, with its own run folder.
_Avoid_: session, job, build

**Incident**:
A symptom observed in production, backed by at least one piece of evidence, whose cause is not yet known. A bug found before production is an ordinary ticket, not an Incident.
_Avoid_: production issue, bug, outage, alert

**Diagnosis**:
What a run's investigation produces from an Incident: the cause, the evidence that cites it, a failing reproduction, the deployed sha it was reproduced against, and a verdict.
_Avoid_: RCA, investigation report, findings

**Reproduction**:
The acceptance item that captures an Incident as a check, proven only when it fails on the deployed ref and passes on the fixed tree; one that never failed is not verified. Before a fix exists it is proven against a Control ref instead, which does not stand in for the proof on the fix. An owner `fix` has one too, for each fix: a check that fails on the PR head the owner saw when they minted the token, and passes after the fix. The Verifier runs that one again on both commits. An Incident's earlier failure is still the run's word.
_Avoid_: repro test, regression test

**Recording check**:
A script's comparison of a crash recorded on the run's simulator with the Incident (`harness ios record check`). It passes only when the crash log's time is inside the recording and the top frames of the app's own code are the Incident's. Other frames are a different Incident, never a pass. A `sim` Reproduction rests on one, and is Run-attested.
_Avoid_: crash proof, video proof

**Try**:
One attempt of phase 0 to make the Incident happen on the deployed ref, made and recorded by `harness try`. The ways go in order: the steps, the conditions of the crash events, sanitizers, then test-only code and a repeat loop. The first three count against the Probe cap. The last two wait on the owner, with the cost named. The first Try that shows a failure ends them, unless the run sets it aside as another failure. The Result file lists every one.
_Avoid_: attempt, ladder alone (the Fix ladder is the Retro's)

**Bisect**:
The search for the first bad commit between the Control ref and the deployed ref, with the check that told the two apart (`harness bisect`). The owner is asked first. It builds at most `[investigate] bisect_builds` commits, and then reports the range left.
_Avoid_: git bisect (the harness chooses the commits itself)

**Control ref**:
A commit believed not to have the Incident's bug, such as the last good release, where the Reproduction has to pass in phase 0. A check that fails there too is "also present", not a failure. Its log is evidence of that commit, never of the run's build. When that commit does not have the feature the bug is in, the control is not applicable: nothing was compared, and the result and the handoff say so with the reason, instead of "passed" or "also present". The harness proposes it when that commit has none of the files the Culprit cites. The run gives the reason in the Diagnosis, or says why the feature is there all the same.
_Avoid_: good ref, baseline, base

**Culprit**:
The change that caused the Incident. The Diagnosis names it with citations in the diff between the Control ref and the deployed ref, or says that the diff did not settle it, and names its PR when the evidence shows one.
_Avoid_: root cause, suspect (that is the result file's key, the cause and the Culprit together)

**Verdict**:
A Diagnosis's conclusion, exactly one of: fix (the cause is in this repo), not-code (config, infra, data or a third party; no PR), cannot-reproduce, or elsewhere (the cause is in another repo or needs several tickets).
_Avoid_: outcome, result, status

**Result file**:
The one file of an investigate run that another program reads (`result.json`): the Verdict, whether the Reproduction is proven, the suspect, what was tried, and the evidence. The harness writes it from the Diagnosis at the gate.
_Avoid_: report, summary

**Diagnosis gate**:
Where an investigate run waits for the owner: go, redirect or stop. Go is refused until the Diagnosis passes its checker and a cold read of that exact Diagnosis is recorded. A go or redirect ends the gate's own wait, or the one that was open when its token was made. Any newer question, a run cap, a Retry cap and a round cap stay open. In the Owner channel it is answered with `autopilot answer --gate`, for the one Diagnosis that was shown. A stop there ends a run that Autopilot started as delivered with its Verdict.
_Avoid_: approval step, checkpoint

**App notes**:
What runs learnt about moving through the app, kept in the main checkout's `.harness/app-notes.md` for later runs, which read it first. A run proposes additions under `## Notes` of its Diagnosis, and the Diagnosis gate shows them. Only an Owner token adds them, apart from the answer to the gate. Git does not see the file.
_Avoid_: learnings, memory, tips

**Hotfix**:
A fix whose base is the deployed ref instead of main, because production lags main. It names where a fix lands, never the Incident itself. Its PR targets a release branch, and the Verifier measures it from there, but only when `[release] branch_template` of the config it trusts can give that branch's name.
_Avoid_: patch, urgent fix

**Forward-port**:
The second change, made by the same run as a second draft PR, that carries a Hotfix onto main with its reproduction proven again there. A Hotfix is not delivered until its Forward-port is settled: a second pull request, or the owner's recorded choice that there is nothing to port. The owner is asked when the cherry-pick conflicts or main has none of the changed files, and only an Owner token or the Owner channel records the choice. The one case where a run owns two PRs.
_Avoid_: backport, cherry-pick (as the name of the obligation)

**Stack adapter**:
The stack-specific half of a build harness (build/test commands, state reachability, proof drivers) that the core calls through fixed hooks.
_Avoid_: plugin, integration

**Adapter protocol**:
The one list of hooks a stack adapter may give, each with what the core does without it.
_Avoid_: adapter interface, adapter API

**Adapter registry**:
The plugin's list of stack adapters by name. A repo's config picks a name from it and cannot add one. Not the Repo registry.

**Generic adapter**:
The minimal stack adapter that only wraps a repo's typecheck, lint and test commands.

**API adapter**:
The stack adapter for HTTP backends. Today: per-run port-ledgered local server (server+inspector port pair; optional `[api] migrate` before boot; optional `[api] seed` via `harness api seed` for local e2e fixtures — not on server start; `harness api coverage-map` tag select / `--generate` unmapped into the worktree map; `harness api e2e` select→ensure-dev→seed→vitest with `--retry=1` / junit / `FLAKE-PASS`; `harness api probe` live calls with script-side Bearer into `verify/calls/` + `calls.md` (optional `--schema` body validation; optional `--negatives` auth/validation companions from the diff; localhost/https only when secrets are set); secrets-cmp WARN when the worktree copy drifts from main; health wait after boot (`[api] health`, else the OpenAPI path) before `.harness-port`; boot log at worktree `.harness-dev.log` (removed on stop / SessionEnd shutdown / cleanup); SessionEnd `shutdown` stops only that session's servers; `gc` reaps gone roots), prove/checks against that localhost with auth redacted in verify artifacts, secrets-by-script-only (copy via `worktree.copy`; the guard deny-list blocks model reads), and OpenAPI contract-diff (`harness api contract-diff`, including `--attribute` for prod-vs-main drift notes).
_Avoid_: API harness, build-api

**Declared break**:
A breaking change to an API's contract that the ticket contract lists in advance. It is the only kind of breaking change a run may deliver; any other is a failure.
_Avoid_: allowed break, accepted breaking change

**Lane**:
The depth of a run, quick or full, chosen by a scripted consequence test rather than by the run's judgment. It is decided before any review, and within a run it only rises: quick can become full, full becomes quick only on an Owner token, and only when the test agrees.
_Avoid_: mode, track

**Review depth**:
The reading the PR asks of the owner. The first row that applies wins: a full, escalated or investigate run is read the diff; a one-way change, more than 1,000 counted lines, or a rule the run added that would lower its own count is read the diff; a Risk area, a Sensitive path or a Run-attested item on a Risk area is read the risky files; otherwise skim. Undo and Size can only raise it. The run cannot lower it.
_Avoid_: risk score, priority

**Sensitive path**:
A changed path the owner always wants to read, matched by a glob from a short built-in list or `[review] sensitive` in the repo's config. It is found in the diff, unlike a Risk area, which the run declares. A config glob is added to the built-in list and cannot remove one.
_Avoid_: risky file, protected path

**Review round**:
One pass of every required reviewer over one commit. The first reads the whole diff. Each later one reads only what changed since that reviewer last covered a commit. Fresh is required in the quick lane. Code and fresh are required in the full lane. One full-lane pass counts as one round. The round count is the most commits any one required reviewer has covered, plus one for each claim the Verifier sent back, except for a Stale base. A merge commit that `harness sync` made with no conflict is not counted, and a sync never resets the count.
_Avoid_: review (for the round), iteration

**Pre-existing finding**:
A review finding whose cause the run did not add or change. The owner is told, and the PR is not blocked. Old code that this change newly breaks is not pre-existing.
_Avoid_: legacy bug, known-red

**Reviewer score**:
How many planted bugs a reviewer caught, and how many false alarms it raised, on the eval set, for one exact version of that reviewer. `harness eval` records it. `harness eval check` fails when the code, fresh-eyes or security reviewer has none, or when the reviewer, the findings schema it follows, or the case set has changed since. Plan and design reviewers are not scored. A planted bug is easier than a real one: the score shows that a change made a reviewer worse, not that the reviewer is good.
_Avoid_: review grade, confidence

**Done checker**:
The checker that decides when a run is finished; a goal-first run ends only when it exits 0. That exit is the run's claim, not a delivery.
_Avoid_: definition of done (as prose)

**Stale base**:
A base that has moved since the change left it, where what is new touches a file the change touches, or does not merge cleanly. `done` and the Verifier both refuse one. The run catches up with `harness sync`, which merges the base in and records it as the run's base, never by a rebase. A conflict in a file the run changed is the run's to resolve. One in any other file waits on the owner, and nothing is merged. A base that moved only elsewhere is not stale. A Hotfix is not asked.
_Avoid_: out of date, behind (that is a reviewer that has not covered HEAD)

**CI fix**:
A delivered PR that the run takes back because its CI is red or it conflicts with its base (`harness ci-fix`, `/harness:build <T> --ci`). The harness reads that from GitHub, never from the run. The usual route and a new Verification follow, and the Review rounds start over only when a Verification had passed. It lowers no Grade and is no Escape; the Scorecard counts it. After an outage CI is restarted instead, once for each commit, on a whole line the harness found in the failed log. That is counted apart, and the run stays as it was. Both are refused while the Verifier works on the claim. Autopilot asks an idle run for one with a **CI turn** (`--ci`).
_Avoid_: owner fix (that is what the owner reported), retry

**Docs pass**:
The rule, in a repo that opts in with `[docs] watch`, that a change to watched code changes its doc too, or the PR's `## Notes` say for that doc why none is needed. `pr`, `done` and the Verifier each refuse otherwise.
_Avoid_: docs waiver (a Waiver is about a risk item)

**Verifier**:
The harness process, not started by the run, that decides whether a run is delivered. Autopilot starts it when a run claims done; the owner starts it with `harness verify`. It takes the tree from the PR head and the check commands from the base (or from the Approved config when the base has none), runs each Proof's command again there, decides the test count, `[done] extra` and the adapter's done gates again, dispatches the reviewers the Lane requires itself, and reads the run folder only for the claim it is checking. What it compares with is the commit where the PR left the base, or, for a Hotfix, its release branch. It refuses a Stale base before all of that.
_Avoid_: auditor, second run

**Verification**:
The Verifier's record for one PR head: the branch and the commit it was measured from, how far the base had moved, what the checks did there, what each replayed Proof did, how many tests ran there and on the base, what each adapter gate said, which items and gates are Run-attested, what the Verifier's own reviewers found, and pass or fail. The run's own reviews and its rejections do not count in it: only the owner dismisses a finding. A pass also ends the owner wait it answers: one whose reason starts with a finding or with the Verifier's name, or that `harness sync` recorded for a Stale base. A dismissal ends the wait about that finding, whatever the check then says. Any other wait stays the owner's. It is kept under the owner's home, never in the repo. One that is missing, altered or about another head is never a pass.
_Avoid_: verdict (that is a Diagnosis's conclusion), attestation

**CI pass**:
A run of the harness workflow in GitHub Actions that did the Verifier's checks and Proof replay on the PR head, with no model, key or secret. It stands in for the Verifier's own only when the workflow that ran is the base's, and the PR head, the base's config and the Proof are the ones the Verifier would use. Otherwise the Verifier does that work itself, so a red or missing one fails nothing. The reviewers always run in the Verifier.
_Avoid_: CI verification (a Verification is the Verifier's record)

**Run-attested**:
A passed Proof the Verifier could not replay on the PR head, so only the run vouches for it: a device, tx or simulator result, a live probe, or one with no command that can run again. The Verification and the PR's `## Proof` both say so. One on a Risk area raises Review depth. It is not a failure, and not the same as not verified.
_Avoid_: unverified, trusted

**Owner token**:
What an owner verb must carry to be accepted: one verb on one ticket, with everything the owner said, used once within 15 minutes. The owner mints it with `harness owner-token` from a terminal that is not the run's, by a tap in Tower, or by an answer in the Owner channel, which calls `autopilot answer`; the run may then apply the verb, but only as the token says. A tap and the Owner channel apply theirs at once, and no other command can use that token. It covers go, redirect, stop, another-round, fix, a device result, a Waiver, an accepted retry-pass, ending an owner wait, giving a run half as much again at its token cap, answering a Blocking question, choosing what becomes of a Forward-port, lowering a Lane, dismissing a Verifier's finding and keeping App notes. One that ends a wait, answers a question or allows another Review round answers only the question it was made for: when the run asks something else first, the answer is too late, and the token is spent.
_Avoid_: approval code, permission

**Unattended**:
A run that never opens a dialog: it parks questions in the clarify file and records its waiting state on disk. One that Autopilot started waits on the owner with a Blocking question, any other on the hub.
_Avoid_: headless, background

**Team repo**:
A repo others also commit to: its harness files stay git-excluded on the owner's machine and are backed up instead.
_Avoid_: shared repo, org repo

**Solo repo**:
A repo only the owner commits to: its harness files are committed, and git history is their backup. While its config is not on the remote's base, no run starts there.

**Bootstrap**:
The one-time skill that inspects a repo and generates its harness config and stack-specific files.
_Avoid_: installer, init

**Acceptance item**:
A numbered, independently checkable claim in a ticket contract, proven by exactly one proof.

**Proof**:
Evidence that one acceptance item holds on the final build, tagged with a single method; an item without one is "not verified", never relabeled. No two items rest on the same command, which means the same tests, whatever other flags it carries. An `api` proof records the calls it made to the local server. A static proof cites the lines it read. An evidence file is one the run saved in its verify folder on this build.
_Avoid_: test result, evidence trail

**Risk area**:
One of transactions, auth, persistence, money or security, declared in a run's intent. Each declared area needs an item tagged for it with a non-static proof; transactions needs a tx proof.

**Waiver**:
The owner's words letting one risk item stay not verified: quoted under `## Waivers` in a contract on the base or an Approved contract, or recorded with an Owner token. A line only the run's copy has does not count. It is reported as WAIVED, never PASS.

**Upgrade proof**:
The proof that existing data survives a migration: a `unit` or `e2e` test on the item tagged `migration`. A run that touches migration needs it, or that item not verified with a written reason.

**Build fingerprint**:
The content hash that identifies a build: the tree that was built, plus whatever the stack adapter adds (for iOS: scheme, destination, pinned runtime, Xcode version). A proof stays valid while the fingerprint is unchanged, even if HEAD moves.
_Avoid_: build id (as HEAD), commit

**Simulator pin**:
The per-machine, git-ignored file naming the simulator device and runtime an iOS run uses. The harness never picks a runtime by version.

**Companion proof**:
An automated proof (for iOS, an XCUITest run as `e2e`) recorded on a `device` item, separate from its device result. It proves in the simulator what it can before the owner's device result. `done` refuses a device item that is not verified until this proof passes, unless the plan review recorded why no simulator test can drive it.

**Device result**:
The owner's pass or fail on a `device` item, recorded after the PR with `harness owner … device-result` and an Owner token. A fail is also a change-request.

**Flaky test**:
A test that failed and then passed on a retry of the same build, or of one whose changes cannot explain the pass. It is listed in the handoff and PR, and blocks `done` when the run added or changed it, or when nothing names the test.

**Known-red**:
A check failure the run proved also happens, with the same signature, on the base commit. The signature keeps the names of the failing tests, digits included. It passes the done checker only when the handoff names the check.
_Avoid_: flaky, pre-existing failure

**Failure class**:
The category a failed check is recorded under (BUILD_FAIL, TEST_FAIL, RUNTIME_BROKEN, LINT, ENV_FLAKY, ENV_BLOCKED, UNVERIFIABLE).

**Did not run**:
What a check is when its command never got to judge the code: the shell refused it, or no test was executed. It is not a pass, and not a failure of any Failure class: it never counts towards a Retry cap, and is tried once more before anyone is told. A command that fails and prints no count is a failure all the same, because a test file that does not compile looks like that.
_Avoid_: test failure, error (for this case)

**Retry cap**:
How many times a run may retry one failure class before it waits on the owner. Until the owner answers, nothing of that class runs again. `status --json` says what failed and how often, and gives the last line of the log apart from it, as evidence.

**Checker**:
A script that enforces a rule by exiting non-zero; the preferred form of any rule that matters.
_Avoid_: validator, linter (unless it is one)

**Scenario pack**:
A named set of canned backend responses that a `mock:<scenario>` proof runs the app against.
_Avoid_: fixture, stub set

**Tap guard**:
The rule that refuses a UI tap on a value-moving control unless a tx proof is armed on a test account. One arming lets one tap through. The simulator snapshot the driver sends has no frames, so a screen that lists a value-moving control refuses every tap; a screen that lists none does not. When a snapshot does include frames, a tap whose centre lands on a value-moving control drawn later is refused. A snapshot older than 60 seconds is refused too. During an iOS run, taps sent from the shell are always refused.

**Secret screen**:
A screen whose UI snapshot shows a secret word (seed, recovery phrase, private key, OTP); its captures can never go into a PR.

**Seed typing**:
`harness ios type <T> --text-env VAR --env-file F` reads VAR from the env file and types it with AXe into the focused masked field. It prints, logs and journals only the character count. During an iOS run the guard lets that command name the env file. A direct `axe` or `idb ui` command stays refused.

**OTP typing**:
`harness ios type <T> --otp` runs `[ios] otp_cmd` and types the first line of its stdout the same way. The command's output is discarded. A failure or a blank first line is retried once. During an iOS run the guard allows that command only as the whole command, so `HARNESS_AXE` cannot replace the program that receives the code. The model does not see the code.

**Review check**:
A learned, repo-local rule triggered by a diff shape. Any finding that cites one is raised to at least P2.
_Avoid_: lesson, lint rule

**Handoff**:
The single file that ends every run, holding the Needs-you list and the decided-for-you statements. With nothing on that list it says "Nothing needs you from this run. It is claimed done, not yet verified.": the run's claim. Only a Verification decides delivery, and no message quotes that sentence.
_Avoid_: summary, report

**Needs you**:
The only channel to the owner: device steps, product calls, approvals and risks no source settles.

**Script-owned key**:
A run-state key that only a harness command may change: status, Lane, review and round keys, waiting keys, and the others `state --set` refuses. The refusal names the command that owns it.

## Operating

**Autopilot**:
The loop that picks up tickets the owner has made ready, starts one run per ticket, watches each run and then its delivered PR, and cleans up after the merge. It never decides product questions, marks a PR ready or merges one.
_Avoid_: mc-autopilot, scheduler, dispatcher

**Live trial**:
A scripted, attended sitting in which Autopilot dispatches several runs against live services, with the owner reached through the Owner channel, and every failure, stall or manual rescue is recorded as a finding. A Live trial proves the harness, not a ticket; what it finds is fixed under the selftests.
_Avoid_: session, live run (a run is one ticket), dogfood

**PR watch**:
Autopilot's watch over a delivered PR until the merge. When a check fails, required or not, or the PR conflicts with its base, the ticket is blocked and the owner is told once. When the PR is green again, it is delivered again. Checks that still run say nothing. It watches only a PR whose current head has a passing Verification, never an adopted ticket's. Such a blocked PR goes back to its run, when that is idle and every check has ended: a CI turn. There are two for each PR without green in between, whatever the run made of them. After that nothing more is sent, and the owner is told once that it is theirs.
_Avoid_: CI monitor, babysitting

**Run cap**:
The most tokens or hours one run may use before it waits on the owner, set per repo (`token_cap`, `hours_cap` in Autopilot's config; 0 is no cap). The owner can set the tokens for one kind of run too: quick, full, or an investigation, which is a kind of its own whatever its Lane. A token cap the owner did not set is computed from Scorecards: 2 times the median of the finished runs of the same kind, once there are 5; else 2 times the median of all the repo's finished runs, once there are 3; else there is none. Until its Lane is set a run has the one of the repo, and a run that escalates has the one of full from then on. The hours are 4, once the repo has a Scorecard to go by. A run that was stopped at a computed cap keeps that number, whatever the median does later. No Proof, review or check depends on how much of a cap is used. At 70% of the token cap (`warn_at`; 0 is never) Autopilot types one message that says what is used and left, and that the Proofs, the reviews and the Verification stay the same. It is no wait and no notice to the owner, and it comes once more only for a higher cap: one the owner set, or that of another kind of run. At a cap Autopilot records an owner wait (`run cap: tokens` or `run cap: hours`), types one message that tells the run to stop, and tells the owner once. It closes, interrupts and blocks nothing. Tokens are input, output and cache writes, without cache reads. Hours are only the time the run was seen working, not the time it waited on the owner or was delivered. The owner's answer lets the run go on past that cap; the other one, or a higher one set later, still holds. At a token cap the owner can also give the run half as much again, once per run (`raise`): one and a half times the cap it was stopped at, where it is stopped again. The owner raises one ticket's cap to any number with `autopilot extend`; it is a new total. Both are kept in the Ledger. An adopted run is counted and never capped.
_Avoid_: budget, timeout, limit; cap alone (that is how many runs go at once), Retry cap (that is one failure class)

**Day ceiling**:
The most tokens that all runs and the Verifier's own reviews may use in one local day of the owner's before Autopilot picks up nothing more by itself. The owner sets it; there is none until they do. It decides only what starts: a run in flight goes on to its own Run cap, a claim is still verified, a delivered PR is still watched, and a start the owner asked for themselves goes through and is counted. What waited is taken after midnight. Only the owner raises it, for that day.
_Avoid_: budget, daily cap (a cap is one run's, or how many runs go at once), quota, limit

**Owner channel**:
The one program that carries a run's questions and news to the owner and brings their answers back. It is Roci, the owner's orchestrator, which lives in its own repo and calls Autopilot (see `docs/adr/0008-roci-is-the-owner-channel.md`). Autopilot stays the one that starts, verifies and watches runs. It shows only what `autopilot status --json` gives it: for a ticket that waits, what happened, what a tap does and the command that only the owner's terminal can run; that a Verification is going on; and whether a loop runs.
_Avoid_: bot, front end

**Tower**:
This harness's own phone channel. It does not run where Roci is the Owner channel. It carries Needs-you items, clarify questions and PR-ready notices to the owner, and it spots new work in chat. It starts nothing without the owner's tap. A blocked notice may carry one button, to allow one more Review round or to clear the wait; the tap mints an Owner token and applies it at once. The only outward write is a drafted Slack reply posted after an explicit Send tap (see `docs/adr/0003-tower-first-outward-slack-write.md`); Don't send drops the draft. One Tower runs at a time, and it takes taps only from the owner, in a private chat.
_Avoid_: bot, inbox, Major Tom

**Tower rule**:
A filter the owner approved with one tap (mute a channel, keyword or repo), applied by a script before any model sees an event.
_Avoid_: preference, memory

**Owner's edit**:
The trigger for a run: the ticket is assigned to the owner, its description carries the ready marker, and the owner's Jira account made the last edit to that description. An edit by any other account starts nothing. Roci uses the owner's account, so its edit counts as theirs (`docs/adr/0009-an-edit-roci-makes-in-jira-is-the-owners-edit.md`, proposed).

**Repo reality**:
The `## Repo reality` table in a ticket contract: each type, screen or module the ticket assumes, mapped to a `file:line` at base or to MISSING with a prerequisite ticket. Checked before the ready marker is accepted.

**Ready marker**:
The line in a ticket description that tells the autopilot the ticket may run.
_Avoid_: flag, label

**Investigate marker**:
The line `- kind: investigate` in a ticket's Owner's notes, beside the Ready marker, that keeps a ready ticket for an investigation. Whoever creates the ticket for an Incident writes it then. Autopilot never starts such a ticket as an ordinary build: it waits, with no notice, for a Request made with `--investigate --evidence`. It is the owner's word under the same Owner's edit.
_Avoid_: bug label, investigate flag

**Ledger**:
The autopilot's own record of every ticket it knows about, claimed before any terminal opens, so a ticket never has two runs. A run the owner started by hand is adopted into it, never started again.
_Avoid_: queue, state file

**Request**:
One ticket the owner asked for with `autopilot start`, kept in a file of its own until a pass takes it. It skips the wait for the next look at Jira and none of the ready checks: the Owner's edit still decides. A full cap, a pause or an outage keeps it waiting. A failed check ends it with the reason. One made with `--investigate --evidence` starts an investigation: its evidence is kept beside the requests, and the ticket stays an investigation after a refusal. Until one is made, a plain one for a ticket with the Investigate marker ends with the reason.
_Avoid_: order, job, trigger (that is the Owner's edit)

**Port ledger**:
The API adapter's on-disk table (`.harness/ports.ledger`) that assigns a localhost **port pair** per run (server from 8800, inspector from 9300) so parallel API runs never share a default. Each row also records the owner session id used by SessionEnd shutdown. Not the Autopilot ticket ledger.
_Avoid_: ports file, port map

**Run status**:
A ticket's place in the ledger: claimed → dispatched → running ⇄ blocked → delivered → cleaning → cleaned. Blocked means the run is waiting on the owner (its own question, or a Run cap it reached), a step failed, or the PR watch found a delivered PR red or in conflict. That last one goes back to delivered when the PR is green, or to running when the run takes it back in a CI turn. Until then its run is over, so it holds no cap slot. A finished run can wait on the owner too, as after a CI restart that was refused: it is blocked, and nothing is sent, until they answer. A failed Verification the run can fix sends the ticket back to running; one it cannot, such as a reviewer that crashed, blocks it. Delivered means a passing Verification exists for the PR's head as it is now; a run whose `done` exited 0 has only claimed it (`claimed-done` in its own state). While a Verifier works on that claim the status stays as it was, and `status --json` says `verifying` beside it, also when the owner started it. A run that ends without a PR has no head to verify, so the owner's answer at the Diagnosis gate closes it. Three statuses are outside that line. Failed means the dispatch went wrong and no build command was sent. Lost means the agent was gone before the run had a PR. Both wait for the owner's `reset`, and nothing retries them. Adopted means somebody else started the run, or the owner took it over: the Autopilot watches it, counts it against the caps while it is live, and never drives it. A ticket still claimed when a pass starts was left by a crash. It is released (taken out of the ledger, so the ready checks run on it again) when no run can exist, and is never dispatched a second time.
_Avoid_: phase, stage

**Live run**:
A run against real repos and live services (Jira, Telegram, a simulator), as opposed to selftests. The first one is milestone M2 of the harness-completion plan.

## Learning

**Scorecard**:
Per-run metrics record used to grade runs and compare them within one harness version. Once a Verification has passed, the items, Proofs, known-reds and test counts come from it (`evidence: verification`). Before that, or without one, they are the run's own word (`evidence: run`), and the scoreboard counts such a run as unverified. Its tokens also say where they went: by stretch of the run (before the Lane, planning, building, each Review round, each fix round, proving, after the claim, and `other` for what the run's record cannot place), by model, and by local day. The scoreboard reads them beside how good the runs were. They decide nothing.

**Escape**:
A defect the owner caught that the harness should have caught. An Overstatement is the one Escape the Verifier catches.

**Overstatement**:
A result the run claimed as passed that the Verifier found false on the PR head: a check, a Proof, the test count, a `[done] extra` command or an adapter gate. It is an Escape of layer `run`, kept in the Verification and listed apart in the Scorecard, and it lowers no Grade. A reviewer's finding, the PR's wording, a contract the owner has not approved, a Stale base, and something the Verifier's machine could not run are not Overstatements.
_Avoid_: false claim, lie

**Grade**:
A run's outcome from the owner's side: A clean · B one code correction · C one fix round, change request or plan defect · D two or more fix rounds or corrections.

**Fix ladder**:
The order a retro fixes a cause in: code first, then a replay-gated review check, then prose, while core-plugin changes are only proposed.

**Retro**:
The periodic pass that turns repeat escapes into checkers first, review checks second, prose last.
