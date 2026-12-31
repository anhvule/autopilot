# Checks and Proofs: route step 8

## Checks, failure classes and retry caps

- Run `harness checks <T>` on the clean tree. If a failure looks like it already happens on base, run `harness checks <T> --baseline`: an identical failure on base counts as known-red: the same tests by name, and the same lines apart from durations, addresses, line numbers and passed-test totals. The handoff names each such check on a line that says `known-red`, as in `- known-red: test — <what also fails on base>`. Any other failure is yours to fix. Each failure is recorded with a failure class and a retry cap: `BUILD_FAIL`, `TEST_FAIL` and `RUNTIME_BROKEN` wait on the owner at the third in a row (exit 3, a Needs-you entry with the last evidence line). From then on `checks` and `prove --cmd` run nothing for that class until the owner answers with `harness owner-token <T> clear` and you run `harness wait <T> clear`, which allows one more try. `LINT` has no cap. A command that never got to judge the code **did not run**, and is no failure: the shell refused it (a syntax error, a program that is not there), or it executed no test (`0 tests ran`, or a clean exit whose log `tests_ran_regex` cannot read, as after a flag that changes the log format). `checks` and `prove --cmd` try it once more by themselves, then exit 1 with `the command did not run` and the first error line. Its row in `checks.json` or `proofs.jsonl` has `did_not_run` with that line. It has no class and no count, so fix the command and run it again. An adapter `failure_class(step, output, run)` hook may refine the class; the generic adapter honours a `failure-class: NAME` line (`ENV_FLAKY` one free retry that does not count, `ENV_BLOCKED` stops that step only, `UNVERIFIABLE` records the item `not-verified`). A pass resets that class's count. The handoff lists each class with its count (`TEST_FAIL 2`).

## Flaky tests

- A test that fails and then passes on an unchanged build is recorded as flaky (`FLAKY <name>`). Name it in the PR body and the handoff. If this run added or changed its file, fix it: `done` refuses otherwise. A failure that named its tests stays open until the command that failed passes, so after rewording a command, run the old one again too. A pass on an unchanged build whose failing output named no test blocks `done`: stop with `harness wait <T> owner "<which command>"`. The owner may accept that one retry-pass; `done` prints both commands. Then name its command in the PR body and the handoff. A later one blocks again.

## Each method

- `unit`, `e2e` and `api` items: `harness prove <T> A<n> --method <m> --cmd "<the test or call>"`. The command's exit decides the result, and its log becomes the evidence. Each item needs its own command: on one build, another item's command is refused. Commands are compared by the tests they select, so other flags don't make them distinct; a program the adapter doesn't know is compared by its words. An `api` command must call the local server: write `http://127.0.0.1:{port}/…` or use `harness api probe`. The harness records the calls, and refuses a command that made none.
- `sim`, `mock`, `tx` and `device` items: `--result pass --evidence <file>`. Save the file under `task/<T>/verify/` (give a `ui-probe` that folder as OUT), and capture it again after any change to the tree: an older file is refused. A `device` pass with no evidence file is refused.
- `static` items: `--result pass --note <path:line read>`. At least one citation from the repo root is required, each must exist in the build, and the line's text is stored with the proof.

## An item that cannot pass

- Anything you can't prove: `--result not-verified --note <why>`. A risk item also needs the owner's Waiver: `harness owner-token <T> waive A<n> "<their words>"`, then `harness owner <T> waive A<n>`. A `## Waivers` line counts only in a contract on the base or one the owner approved, never one you wrote. Then the verify index, the PR `## Proof` line and the handoff must say WAIVED, not PASS.
- A `device` item left `not-verified` also needs a passing companion: `harness prove <T> A<n> --method e2e --companion --cmd "<the XCUITest>"`. That row stays separate from the device result. `done` accepts it, or a plan review whose `exemptions` say why no simulator test can drive the item (camera, push, real hardware).

## Migration

- When the lane touches `migration`, the item tagged `migration` needs a passing `unit` or `e2e` test of the upgrade path, or `not-verified` with the reason, quoted in the handoff. `done` refuses anything else.

## What the Verifier can replay

- The Verifier runs each `--cmd` again on the PR head, in another worktree and against a server of its own. Write `{port}`, `{mock_port}` and `{root}`, name a secret by its variable (`Bearer $TOKEN`), and commit what the command needs. A `sim`, `tx` or `device` pass, `harness api …` as the command, and a pass with only an evidence file can't be replayed: `prove` prints `RUN-ATTESTED`, and that item's line in the PR's `## Proof` must say `Run-attested`. So prefer a command that can be replayed.

## When a Proof goes stale

- Proofs belong to the build fingerprint: the tree's contents, plus on iOS the scheme, the claimed simulator, the pinned runtime and the Xcode version. Committing that same tree keeps them. Changing a tracked file, or those inputs, means proving again.
