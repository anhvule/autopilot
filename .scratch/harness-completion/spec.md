# Spec: Completing the harness, milestones 0–2

**Status:** ready-for-agent

Source plan: `docs/plans/2026-12-harness-completion.md` (settled decisions Q1–Q28), from the gap analysis `docs/2026-12-04-gap-analysis.md`. Vocabulary: `CONTEXT.md`. Architecture: ADR 0001 (shared core + stack adapter), ADR 0002 (goal-first; no staged routers), ADR 0004 (hooks fail closed), ADR 0005 (proofs belong to a build fingerprint). Tickets: `.scratch/harness-completion/issues/01`–`13`.

This spec covers milestones M0 (green suite), M1 (safety) and M2 (first live run). Milestones M3–M11 are listed in the plan with done-when lines; each gets its own grilling and spec when it starts.

## Problem Statement

The harness has never run against a live service, and it is not yet safe to. The suite is red on Python 3.12: `hub new` silently drops trailing words when `--ask-file` is given. Secret files are protected mainly by the guard hook: the settings deny only `Read`, against a shorter list than the guard's, and a folder-wide Grep or a shell read through `python -c`, `source`, a `<` redirect, `git show` or `printenv` gets past both. Backups sit on one disk. The iOS adapter picks the newest simulator runtime, so a new Xcode silently changes what proofs ran on. A `risk` item can be recorded `not verified` with no consequence, and a run can carry any number of acceptance items. A run can fail the same way forever, because nothing counts failures. PR media pushes any image, a seed-phrase screen included. The tap guard reads only an element's label, so a value control drawn over an innocent one, or a shell tap behind `eval`, gets through. A run that needs to sign in with a seed or OTP has no safe way to type it.

Until these are closed, a first live run on a real repo risks leaking secrets, moving value, or producing proofs nobody can trust. And until a live run happens, the unattended-operation gaps can only be guessed at.

## Solution

Thirteen tickets, each one draft PR.

- **M0.** `hub new` refuses `--ask-file` with trailing words on every Python and leaves no folder behind. The suite is green. Gap-closure ticket states and the README are honest.
- **M1, secrets.** One secret list generates settings deny rules for every tool that takes them, `Bash` read verbs included. The guard closes the paths rules cannot express and the references state what is left.
- **M1, backups.** Snapshots go to dated folders in the hub, committed and pushed; `retro` brackets its changes with snapshots.
- **M1, proof integrity.** A per-machine **simulator pin** replaces "newest runtime" and joins the build fingerprint. Runs declare **risk areas**; each needs a non-static proof or an owner **waiver**, and a run has 2–6 acceptance items. Every failed check records a **failure class**, and a **retry cap** per class hands the run to the owner instead of looping.
- **M1, iOS value safety.** PR media accepts only captures taken with a UI snapshot and refuses **secret screens**. The tap guard refuses `eval` and variable-held shell commands, hit-tests taps against covering elements, and refuses Confirm/Approve unless armed. Seeds and OTPs are typed by one guarded script command that never prints them.
- **M2.** A **live run**: Autopilot picks scratch tickets on one API repo and one iOS repo, and every failure becomes a ticket row.

Success is measured by checker exit codes and selftests, not prose; M2 by its findings file.

## User Stories

1. As an owner, I want this plan, spec, tickets and glossary terms on `main` through the planning branch's own PR, so that every run reads the same source of truth.
2. As a hub user, I want `hub new <slug> --ask-file f "extra words"` refused on every Python version, so that my words are never silently dropped.
3. As a hub user, I want a refused `hub new` to leave no task folder behind, so that a typo does not leave debris.
4. As an owner, I want `python3 selftest.py` green on macOS with Python 3.12, so that the done bar is real.
5. As an owner, I want each gap-closure ticket's status and checkboxes to match its merged PR, so that the tracker tells the truth.
6. As a new user, I want the README's example paths to be generic and its deferred list to point at this plan, so that the README neither leaks a home folder nor claims parked work is abandoned.
7. As an owner, I want one secret list in the harness, so that settings and guard never disagree about what is secret.
8. As an owner, I want my repo's settings to deny `Read` and `Edit` of every secret pattern, at any depth, so that Claude Code itself refuses them even if a hook fails.
9. As an owner, I want settings deny rules for shell read verbs (cat, head, tail, less, grep, rg, sed, awk, cp, mv, tee, xxd, strings, source and similar) on secret patterns, so that the common shell reads are refused before the hook runs.
10. As an owner, I want `Grep` denied on secret patterns where Claude Code supports a path rule for it, so that content search is covered too.
11. As an owner, I want my own deny rules and `[secrets] patterns` kept when bootstrap regenerates settings, so that regenerating never weakens my setup.
12. As a hub owner, I want hub `init` to write the same deny rules, so that the hub is protected like any repo.
13. As an owner, I want `harness doctor` to fail when any generated deny rule is missing, so that drift is caught.
14. As an owner, I want a Grep over a folder that holds a secret file the tool would search to be refused, so that folder-wide search cannot read secrets.
15. As an owner, I want `python -c`, `node -e`, `ruby -e` and `perl -e` naming a secret file refused, so that interpreters are not a side door.
16. As an owner, I want `source` or `.` of a secret file, and `<` redirection from one, refused, so that loading secrets into the shell is not allowed.
17. As an owner, I want `git show`, `git diff`, `git log -p` and `git cat-file` on a secret path refused, so that history is not a side door.
18. As an owner, I want `printenv`, `env` and `set` refused in any command that also sources a secret file, so that values cannot be dumped after loading.
19. As an owner, I want the shell read forms the guard cannot catch listed as a stated limit in the references, so that I know exactly what is not covered.
20. As an owner, I want `harness backup` to write a dated snapshot into my hub when the repo has one, so that a lost disk does not lose a team repo's harness.
21. As an owner, I want the snapshot committed and pushed to the hub's remote, so that it lives off this machine.
22. As an owner, I want no new snapshot when nothing changed, so that history stays readable.
23. As an owner, I want `doctor` to warn when the hub has no remote, so that I know backups are still local.
24. As an owner, I want `retro` to snapshot before and after it applies changes, so that every learned change can be rolled back.
25. As an owner, I want `restore` to read the latest dated snapshot by default and still be a dry run without `--apply`, so that restoring stays deliberate.
26. As an owner, I want the existing secret-name and secret-content refusals to keep applying to hub snapshots, so that backups never carry secrets.
27. As an iOS run, I want the simulator chosen from a per-machine pin (device and runtime), so that a new Xcode runtime never silently changes what my proofs ran on.
28. As an owner, I want the pin overridable by environment variables, so that I can try another runtime without editing files.
29. As an owner without a pin, I want `harness ios sim` and `doctor` to fail with a suggested pin, so that setting one is a single copy-paste.
30. As an owner, I want the pin file git-ignored in solo and team repos alike, so that one machine's runtimes are never pushed to another.
31. As a done checker, I want the runtime in the iOS build fingerprint, so that a proof on one runtime is stale on another.
32. As a hub owner, I want contracts still refused when they pin a device, so that devices stay a repo-machine concern.
33. As a run, I want my intent to declare `Risk areas:` (transactions, auth, persistence, money, security, or none), so that the risk I carry is explicit.
34. As a done checker, I want every declared risk area covered by at least one item tagged for it with a non-static proof, so that risk is proven where it lives.
35. As a done checker, I want the `transactions` area to require a `tx` proof, so that money movement is proven by a real transaction.
36. As an owner, I want a risk item that is `not verified` to fail `done` unless the ticket contract quotes my waiver under `## Waivers`, so that skipping a risky proof is my decision.
37. As an owner, I want waived items reported as WAIVED, not PASS, in the verify index, PR body and handoff, so that a waiver is never mistaken for a proof.
38. As a run, I want a contract with fewer than 2 or more than 6 acceptance items refused at intent time, so that runs stay small enough to prove.
39. As an owner, I want existing `[method, risk]` intents to fail with a message naming the new form, so that old intents are migrated deliberately.
40. As a run, I want each failed check recorded with its failure class, so that repeated failures are visible.
41. As an owner, I want the third failure in a capped class to set the run waiting on me with a Needs-you entry, so that a run never loops forever.
42. As a run, I want lint failures uncapped, so that auto-fixable problems do not stop me.
43. As a run, I want one free retry on an environment flake, so that a flaky network does not cost a fix attempt.
44. As a run, I want an environment that is blocked to stop only that step, so that the rest of my checks still run.
45. As a run, I want an unverifiable check recorded as `not verified`, so that it flows into the waiver rule instead of looping.
46. As a stack adapter author, I want an optional hook to refine a failure's class, so that stack-specific environment failures are classed correctly.
47. As an owner, I want the failure history in the handoff, so that I see what the run fought with.
48. As an iOS run, I want `harness media` to accept only captures recorded together with a UI snapshot, so that every image has a known screen behind it.
49. As an owner, I want a capture refused when its snapshot shows a secret word (seed, recovery phrase, private key, mnemonic, OTP, or my `[ios] secret_words`), so that secret screens never reach a PR.
50. As an owner, I want dev-menu screens flagged, so that internal screens are reviewed before publishing.
51. As an owner, I want during an iOS run any shell command using `eval`, or whose command word is a variable expansion, refused, so that a shell tap cannot hide behind indirection.
52. As an owner, I want `bash -c` and `sh -c` refused during an iOS run, so that nested shells are not a side door.
53. As an owner, I want the `eval` limit removed from the references once closed, so that documented limits stay true.
54. As an owner, I want a tap refused when its point lands on a later-drawn value control, so that a covering confirm button cannot fire a real transaction.
55. As an owner, I want taps on Confirm or Approve refused anywhere unless the run is armed, so that approvals are always deliberate.
56. As an owner, I want a tap refused when the latest snapshot is older than 60 seconds or has no frames, so that the guard never judges from a stale screen.
57. As an owner, I want, if the simulator UI tools report no frames, taps refused on any screen showing a value control, so that the guard fails closed.
58. As an iOS run that must sign in, I want `harness ios type --text-env VAR --env-file F` to type a seed for me, so that I never see or handle it.
59. As an owner, I want typing refused unless the focused field reads as masked, so that a seed is never typed into a visible field.
60. As an owner, I want the typed value never printed, logged or journaled, only its length, so that transcripts stay clean.
61. As an owner, I want the guard and settings to let exactly that command through during an iOS run, even though it names a secret file, so that the safe path is the only path.
62. As an iOS run, I want an OTP fetched by my repo's `[ios] otp_cmd` and typed the same way, so that two-factor sign-in works unattended.
63. As an owner, I want the OTP command's output discarded and never shown to the model, so that codes stay out of context.
64. As an owner, I want `doctor` to check the UI driver that typing uses, so that a missing tool is caught before a run.
65. As an owner, I want a first live run on one API repo and one iOS repo before the Autopilot gaps are built, so that their designs come from evidence.
66. As an owner, I want every failure of the live run written as a row mapped to a new or existing ticket, so that nothing found is lost.
67. As an owner, I want the live run to say which proofs it could not do (for example `tx` with no test wallet), so that its coverage is honest.

## Implementation Decisions

- **G1.** `hub new` validates slug, kind and ask before creating anything. `--ask-file` together with positional words is a usage error, decided in the command itself rather than through `parse_known_args` leftovers, so it behaves the same on every Python. The dead duplicate return goes.
- **One secret list.** The guard's built-in secret patterns, plus `[secrets] patterns`, are the single source. The bootstrap deny list stops being a separate constant. Exceptions such as `.env.example` stay guard-side; deny rules cannot express them, and today's deny list already has the same limit.
- **Generated deny rules.** From each pattern, bootstrap and hub `init` generate `Read` and `Edit` rules (bare and `**/` forms), a `Grep` rule where Claude Code accepts a path rule for it, and `Bash` rules for the source's read verbs. The exact rule syntax, the `Grep` support and how `Bash` wildcards match are checked against current Claude Code docs at the start of ticket 02. Regeneration merges: owner rules are kept, generated rules are replaced. `doctor` compares the settings against the generated set.
- **Guard secret paths.** Grep with a folder path (or none) is refused when that folder holds a secret-named file the Grep tool would search. Whether the tool skips git-ignored files is checked at ticket start; if it does, only non-ignored secret files count. Bash: interpreter one-liners naming a secret file; `source`/`.` and `<` from a secret file; git history readers on a secret path; `printenv`/`env`/`set` in a command that also sources one. What remains is listed under a "stated limits" heading in the build references.
- **Backups.** When `[hub] tasks_dir` is set, the default destination is the hub's `backups/<repo>/<date>/`. The hub must not ignore that folder. After writing, the script commits in the hub and pushes when a remote exists. Hash-skip, manifest, the secret refusals and the dry-run restore stay. `retro` calls backup before and after applying changes. `doctor` warns on a hub with no remote. `--dest` still overrides.
- **Simulator pin.** A per-machine JSON file in the repo's harness folder holds `device` and `runtime` ids; two environment variables override it. Bootstrap ignores it in solo and team repos. Device selection uses the pin and never picks by version; with no pin, the sim claim and `doctor` fail and print the newest installed runtime and a matching device as a suggestion. The iOS fingerprint hook adds the runtime. `references/ios.md` drops "newest runtime". The hub's rule against device pins in contracts is unchanged.
- **Risk areas.** `intent.md` gains a `Risk areas:` line with one or more of `transactions`, `auth`, `persistence`, `money`, `security`, or `none`. The risk tag becomes `risk:<area>`. The verify checker requires, per declared area, at least one item tagged for it with a non-static pass, and a `tx` pass for `transactions`. This is a core rule for every adapter, since money, auth and security apply to API runs too.
- **Waivers.** The ticket contract gains an optional `## Waivers` section: one line per item id with the owner's quoted words. A risk item recorded `not verified` passes `done` only when waived; the verify index, PR body and handoff show it as WAIVED. This reuses the declared-in-contract parsing from gap-closure tickets 04 and 08.
- **Item count.** Intent and contract must carry 2–6 acceptance items; outside that range `intent` fails with the count.
- **Failure classes.** `checks` and `prove --cmd` record a class for every failure in run state: by default the class of the step (build, test, lint, server), refined by an optional adapter hook. Caps: `BUILD_FAIL`, `TEST_FAIL`, `RUNTIME_BROKEN` 2 retries, so the third failure stops; `LINT` none; `ENV_FLAKY` one free retry that does not count; `ENV_BLOCKED` stops that step and records why; `UNVERIFIABLE` records the item as `not verified`. A pass in a class resets its count. At the cap the run sets `waiting: owner`, writes a Needs-you entry with the last evidence line, and exits non-zero. The handoff lists the failure history. Other source classes (`UI_MISMATCH`, `SPEC_SUSPECT`, `PLAN_DEFECT`, `REQ_GAP`) belong to the staged pipeline ADR 0002 replaced and are not added.
- **Secret screens.** The guard's post-tool step records each simulator screenshot with the labels of the latest UI snapshot into the run's capture log. `harness media` refuses a file that is not in the log, refuses one whose labels match a secret word (built-in list plus `[ios] secret_words`), and flags dev-menu words. Upload stays the `harness-media` branch.
- **Indirection refusal.** During an iOS run the guard refuses Bash commands that use `eval`, whose command word is a variable expansion, or that run `bash -c`/`sh -c`. This fails closed instead of parsing.
- **Covering elements.** The post-tool step caches each snapshot's elements with frames and draw order, with a timestamp. A tap's point (the centre of its element) is hit-tested against later elements; landing on a value control refuses. Labels Confirm and Approve (and `[ios] approve_words`) refuse unless armed, and an armed tap still consumes the one-shot arming. A snapshot older than 60 seconds or without frames refuses. Whether the simulator MCP reports frames is checked at ticket start; if not, the fallback refuses any tap on a screen where a value control is visible.
- **Typing by script.** `harness ios type` reads the variable from the env file itself, checks the focused field is masked through the UI driver's accessibility dump, types through the driver and prints only the character count. `--otp` runs `[ios] otp_cmd` instead and discards its output after typing. The UI driver (AXe or idb) is chosen at ticket start; `doctor` checks it. The guard and the generated `Bash` deny rules carve out exactly this command; any other shell use of the driver stays refused.
- **Live run.** Ticket 13 is a manual, scripted session: bootstrap both repos, set the simulator pin, write 2–3 scratch tickets per repo in Linear with owner's notes, run Autopilot with Tower in shadow, and record every failure in `.scratch/harness-completion/live-run-findings.md` with its mapping to an M3–M11 row or a new row in the plan.

## Testing Decisions

- **What a good test is:** it drives the harness the way Claude Code or the owner does and asserts on exit codes, printed gate lines and files written. It never asserts on internal functions or data shapes a refactor could change.
- **Test point A, the hook command.** Run the hooks-config command with tool-call JSON on stdin; assert exit 0/2 and the message. For tap tests, send a PostToolUse snapshot (elements with frames) first, then the PreToolUse tap. Covers tickets 03, 09, 10 and the guard side of 11. Prior art: `tests/test_guard.py`, including the one-shot tx arming and shell-tap tests.
- **Test point B, the harness CLI on the `Repo` fixture**, with `harness done` as the final judge. Covers tickets 05, 06, 07, 08, 11 and 12. Prior art: `tests/test_harness.py` for full quick runs, `tests/test_ios.py` with `fake_simctl`, fake check commands that fail on demand.
- **Test point C, the bootstrap and backup CLI.** Run bootstrap, hub init and backup; read the written settings, the hub folder and a temporary bare git remote. Covers tickets 02 and 04. Prior art: `tests/test_bootstrap.py`, `tests/test_hub.py` init tests.
- **Test point D, the hub CLI.** Covers ticket 01. Prior art: `tests/test_hub.py` `test_slug_rules`.
- **New test doubles, not new seams:** a fake UI driver beside `fake_simctl` that serves a canned accessibility dump and records typed text (tickets 11, 12); snapshot fixtures with frames (ticket 10); a fake OTP command (ticket 12).
- Ticket 13 has no automated test; its done bar is the findings file.
- Every ticket ends with `python3 selftest.py` passing on Python 3.11+.

## Out of Scope

- Milestones M3–M11: unattended operation, review integrity and lenses, core-run parity, API and iOS adapter depth, hub and learning, auto-merge chains, Codex, second brain. Each has a done-when line in the plan and its own grilling.
- Gap analysis §6: staged pipelines, hand-built harnesses, Herdr.
- A sandbox-level secret block, OCR of PR media, GitHub user-attachment upload, and a hub-side requirement for risk tags (follow-up ideas in the plan).
- The iOS source's extra failure classes tied to staged planning.
- A simulator slot pool, device prep, locks and leases (M7).

## Further Notes

- Ticket 01 goes first: every ticket's done bar is the suite. After it, these chains can run in parallel: 02 → 03 → 09 → {10, 11 → 12}; 04; 05; 06 → 07; 08. 09 and 10 wait because they edit the same guard code. 11 waits on 09 because both change how the guard treats shell commands during an iOS run. 07 waits on 06 because `UNVERIFIABLE` feeds the waiver rule.
- Ticket 13 needs every M1 ticket merged; the owner names its repos, Linear team and Telegram bot when it starts.
- After the planning PR merges, the owner deletes the untracked leftover tickets under `.scratch/deferred-capabilities/issues/` in the main checkout.
