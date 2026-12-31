# iOS runs

Read this when `.harness/config.toml` says `adapter = "ios"`. Below, `harness ios …` means `python3 "<build skill>/scripts/harness.py" ios …`.

## Simulator: one per run

- Run `harness ios sim claim <T>` before the first build. It creates and boots `harness-<T>` from the simulator pin and records `sim_udid`. The pin is `.harness/simulator-pin.json`: `{"device": "<SimDeviceType id>", "runtime": "<SimRuntime id>"}`. Bootstrap git-ignores that file. `HARNESS_SIM_DEVICE` and `HARNESS_SIM_RUNTIME` override it. With no pin, `claim` and `doctor` fail and print a suggested pin (the newest installed runtime and a matching device) to copy into the file. The harness does not choose a runtime by version. A later claim, and `checks`, `prove` and `done`, boot or accept the simulator this run already recorded only when its runtime is the pin's. Otherwise they fail and name `harness ios sim release <T>`. The next `bootstrap` or `init` writes the pin's git ignore; until then `doctor` reports it missing from `.git/info/exclude`. The commands in config use `{sim}`, so `checks` and `prove --cmd` always build for that concrete simulator. A generic destination picks x86_64 and fails at link on arm64-only libraries.
- The build fingerprint mixes the worktree with `[ios] scheme`, every `-scheme` in the typecheck and test commands (quoted names stay whole), the claimed simulator (`sim_udid`), the pinned runtime and the Xcode version (`xcodebuild -version`, both lines). A proof stays valid when that same tree is committed, and goes stale when the scheme, destination, pinned runtime or Xcode version changes. `HARNESS_XCODE_VERSION`, when set, replaces the `xcodebuild` read for that process.
- Every `doctor` run checks `tests_ran_regex` against the bundled Xcode 27 fixture `xcode27-test-without-building.log`. A regex that captures nothing is a FAIL, including the old `Executed (\d+) tests?` line. `doctor --full` creates a simulator from the pin, substitutes its id for `{sim}` in typecheck and test, runs typecheck, then the test command on base, saves `.harness/doctor/typecheck.log` and `.harness/doctor/round-trip.log`, and prints the count. A count of 0, or no match, is a FAIL. A failed typecheck stops before the test command. Plain `doctor` does not run that round trip. The logs stay on this machine: they are git-ignored and left out of backups. The next `bootstrap` or `init` writes the git ignore; until then `doctor` reports `.harness/doctor/` missing from `.git/info/exclude`.
- `checks` runs `build-for-testing` as the typecheck and `test-without-building` as the test. **0 tests executed is never a pass, and neither is a log with no recognisable count.** After a clean exit both mean that the command did not run ([proving.md](proving.md)): `-parallel-testing-enabled NO`, for one, changes the log format. The default `tests_ran_regex` reads an XCTest summary (`Executed N tests`) and a Swift Testing summary (`Test run with N tests`). xcodebuild prints `Executed 0 tests` for a Swift Testing-only run; that zero is added to the Swift Testing count, so it does not hide a real pass. When the log has neither summary, each distinct `Test case '…' passed` or `failed` line counts once: a failure counts as run, and the same case on another clone counts once. A summary line still wins when one is present. A `tests_ran_regex` in config replaces the default. A config that still has the old `Executed (\d+) tests?` line is left as written: paste the pattern `harness detect` prints, or a Swift Testing-only run keeps failing as 0 tests. A plain build doesn't compile the test target under a test plan.
- When the test log names parallel clones (`Clone N of …`), `checks` prints `parallel clones: N` under the test result. A test whose every `failed` line is on a clone is printed as `clone-only failure: <name>`. A newly added UI test is run twice in the full-suite configuration before review.
- `/harness:build-cleanup` releases the simulator and stops the mock. To do it mid-run: `harness ios sim release <T>`.
- A device named in a spec is a preference. A simulator other than the named one is a proof, as long as the evidence names the simulator it ran on.

## Recording an Incident's crash (`--investigate`)

A crash you reproduce on the simulator is your word until a script has compared it with the Incident. So record it, in phase 0, on a build of the deployed ref:

1. `harness ios record start <T>`, then drive the app until it crashes, then `harness ios record stop <T>`. The harness makes the recording itself, on the simulator this run claimed, so its start and end are not yours to say. Add `--display <id>` when the device has more than one screen; the refusal lists them.
2. Find the crash log macOS wrote, `~/Library/Logs/DiagnosticReports/<App>-<time>.ips`. It can take some seconds.
3. `harness ios record check <T> --crash <that .ips> --incident task/<T>/evidence/<the Incident's crash log>`. The Incident's log is one that was handed over or that a Probe returned: Apple's `.ips`, or text with frames as Apple and Crashlytics write them (`3  App  0x… Cart.total() + 96`). Never write one yourself.

- **`RECORDING PASS`**: the crash log names the recorded simulator, its time is inside the recording, and the top 3 frames of the app's own code are the Incident's (fewer when the Incident's log has fewer). Frames of the system and the compiler are left out, and so are line numbers.
- **`RECORDING FAIL … a different Incident`**: you found another crash. Never call it a Reproduction. Say so under `## Tried`, and go on looking for this one.
- **Any other `RECORDING FAIL`** says what is missing: the time, the simulator, or a log with no symbols. Record again, or get a symbolicated log.
- The recording, the crash log and what the script said are kept as `evidence/recording-<n>.mov`, `.ips` and `.txt`: cite the `.txt`. What the script said is also added to `tried` in `result.json`. Only the last recording counts.
- The script cannot see which commit the crashed build came from: name it in the Diagnosis.

When no `unit`, `e2e` or `api` command can show the crash, plan the Reproduction as `[sim]`. After the fix, drive the same steps on this run's build, save what you see under `task/<T>/verify/`, and record `harness prove <T> A1 --method sim --reproduction --result pass --evidence <it>`. It is refused unless the last check passed for this deployed ref. The Verifier cannot replay it, so it is Run-attested: the PR's `## Proof` line says so and gives the first line of the `.txt`.

## XCUITest as an e2e proof

An XCUITest run by `xcodebuild test-without-building … -only-testing:<UITests>/<Class>/<test>` is a valid `e2e` proof. Record it with `prove <item> --method e2e --cmd "…"`. On a `device` item, record it as the companion, separate from the device result: `prove <item> --method e2e --companion --cmd "…"`. The UI driver is for exploring screens. It is not required for proof.

A UI test's figures must not depend on the simulator's existing data or region. Build that isolation into the app: a DEBUG-only launch argument that starts an empty in-memory store, and a test launch with a fixed `-AppleLocale` (for example `en_US`).

## Driving the app

- The UI driver is the `mobilebuildmcp` MCP server, at the version pinned in `adapters/ios.py`. Build and launch with `build_run_sim`, passing `simulatorId` = `sim_udid`, plus `launchArgs`.
- Dispatch `harness:ui-probe` per state. It returns files, and its context dies with it. Keep screenshots inside the probe and read accessibility text, not images.
- **Reachability ladder:** deep link → launch args (DEBUG mocks, feature flags, mock base URL) → UI steps.
- **App-group or plist writes** need the simulator shut down first, because cfprefsd caches them.
- **SourceKit diagnostics inside worktrees are phantom.** Trust the build.
- A SwiftUI "type-check timeout" after adding a modifier is global to the modifier chain: extract a `ViewModifier`.
- Put accessibility ids on leaves. An id on a container hides its children's ids.

## Typing a seed or one-time code

- `harness ios type <T> --text-env VAR --env-file F` reads VAR from the env file itself and types it into the simulator this run claimed. The value is never printed, logged or journaled. The command prints `typed N characters` and writes that same line to the journal and `logs/type.log`.
- `harness ios type <T> --otp` runs `[ios] otp_cmd` in the worktree and types the first line of its stdout the same way. The command is a shell command, so a pipeline works. Stdout past the first line, and all of stderr, are discarded. A non-zero exit or a blank first line is tried once more; the second failure exits with that command's status and prints `otp_cmd failed (exit N)`, or `otp_cmd produced no code` when the status is 0. Neither line includes the output. With no `[ios] otp_cmd`, the command fails and names the setting. `--otp` does not take `--text-env` or `--env-file`. An unmasked field is refused before `otp_cmd` runs, so a one-time code is not spent on the wrong field.
- The typing driver is AXe (`axe`), not the mobilebuildmcp tap driver. `axe type --stdin` keeps the value off the command line. `axe describe-ui` is the accessibility dump. A field reads as masked when its type is `SecureTextField` or its role says secure as its own word (`insecure` does not count), and the dump does not show the value. A text view counts as a text field. AXe does not report which element is focused, and requesting traits returns an empty tree on Xcode 27: when the dump has no focus flag, the screen must have exactly one text field and it must be masked. A `focused` flag, when a dump has one, is where the keystrokes land, and that element must be the masked field. Assigning `HARNESS_AXE` on the command, or hiding a second command in `env -S`, is refused.
- `doctor` fails when `axe` is not on PATH. `HARNESS_AXE` overrides the command.
- During an iOS run the guard allows the env-file command to name the env file when it is the whole command and the path is literal. `harness ios type <T> --otp` is allowed the same way: the whole command, no other flag. Assigning `HARNESS_AXE` on either command, a second command, or `env -S` is refused, because that swaps the program whose stdin is the secret. `cat` of the env file stays refused, and so does a substitution (`--env-file $(cat .env)`). Every direct `axe` or `idb ui` command stays refused, including `axe type` and `axe describe-ui`. The settings deny rules name read verbs, so they do not match these commands. A missing env file is reported without its path. Claim a simulator first (`harness ios sim claim <T>`).
- Running `[ios] otp_cmd` from the shell prints the code into the transcript. Use `harness ios type <T> --otp`. The guard does not match that config command itself.

## Mock backend (`mock:<scenario>` proofs)

- Scenario packs live in `.harness/mock/<scenario>/routes.json`; the format is in `adapters/ios_mock.py`.
- Start one with `harness ios mock start <T> <scenario>`, then get the app's launch args from `harness ios mock args <T>`.
- A check command may use `{mock_port}`. The Verifier then starts the mock itself, with the scenario in `[ios] check_mock`, or the base's only pack when that is not set.
- Every request lands in `verify/mock-requests.jsonl`. Cite the matching lines as evidence, and treat an unmatched route (501) as a finding.
- A mock proof is never the real proof. The PR body says "mock-only — real proof owed by <integration T>".

## Value-moving taps (`[app] moves_value = true`)

- The tap guard refuses:
  - a coordinate touch
  - a tap on an elementRef no snapshot has shown yet
  - a tap when the latest snapshot is older than 60 seconds
  - a tap when the snapshot's `count` is higher than the number of elements it lists
  - a tap on a control whose label, value or id reads as value-moving (Buy, Send, Pay, Sign, Confirm, Approve, plus `[ios] approve_words`)
- mobilebuildmcp 2.7.1 sends a compact capture. `targets`, `scroll` and `text` are `ref|action|role|label|value|id` rows and there are no frames. While any listed row is value-moving, every tap is refused, armed or not, because the guard cannot see what the point would hit. A screen that lists no value-moving control can be tapped.
- When a snapshot does include an `elements` array with a frame on every element, the guard hit-tests the centre of the named element against elements drawn later. Draw order is that array's order. The tap lands on the topmost element whose frame contains the centre. When that element is value-moving, the tap is refused even while a tx proof is armed, and the refusal does not consume the arming. The centre is what this rule uses. A switch in the driver itself is tapped nearer its trailing edge; that difference only matters for a snapshot that actually includes frames.
- Do not edit `ui-refs.json`. The guard writes it.
- To prove a `[tx]` item:
  1. Run `harness ios tx arm <T> A<n> --account "<test account>"`. One arming lets one value-moving tap through. It expires after 15 minutes if unused.
  2. Tap that one control through the UI driver. The guard clears the arming and writes a journal line. A second value-moving tap needs another arming.
  3. Run `harness ios tx disarm <T>` if the arming is still unused. `done` refuses while tx is still armed.
- During an iOS run the guard also refuses shell taps (`axe`, `idb ui`, `cliclick`, `osascript` clicks), armed or not, including after `sudo`, `env`, assignments, and newlines. Use the UI driver.
- During an iOS run the guard refuses indirect shell commands instead of parsing them: `eval`, a command word that is a variable expansion (`$X`, `${X}`, `"$X"`), and `bash -c` or `sh -c` (and `dash`, `zsh`, `ksh`, `ash`). A path (`/bin/bash`), a short option cluster that includes `c` (`bash -lc`), a prefix (`time`, `!`, a redirection, `then`/`do`), a backslash-newline, and the inside of `$(...)` count the same. So does a shell with no script file that reads one from a pipe or a here-string.
- If there's no test account, record `not-verified` and add a `[device]` item in the handoff.

## Design review (contract has `## Design`)

1. Prove the screens first, so the evidence exists.
2. Dispatch `harness:design-reviewer` with ROOT, RUN, the evidence files and `OUT=task/<T>/reports/design-review.json`.
3. Record the result with `harness ios design <T> --file <OUT>`. It writes `reports/design.json`, which `done` reads. The guard refuses any other write to that file.
4. A MISMATCH is a defect: fix it, re-prove, and review again. `done` needs MATCH at HEAD.

## PR media

When the diff touches UI files (`[ios] ui_globs`), `done` needs an image in the PR body. The Verifier checks that again on the PR. It cannot repeat a design review, so it lists one as Run-attested.

1. Take `snapshot_ui`, then a simulator `screenshot` with `returnFormat` `path` (a base64 screenshot leaves no file to record). The guard records that file with the snapshot's labels in the run's capture log. A screenshot with no snapshot before it is not recorded. A later snapshot that names no elements leaves the previous labels in place.
2. Run `harness ios media <T> <screenshots…>`. It accepts only files in that log. A label matching a secret word (`seed`, `recovery phrase`, `private key`, `mnemonic`, `otp`, plus `[ios] secret_words`) refuses the whole push and names the word. A dev-menu label (`dev menu`, `developer menu`, `debug menu`) is accepted and printed as `FLAG dev-menu`. Anything it accepts is pushed to the `harness-media/<t>` branch, never the PR branch, and printed as image markdown.
3. Paste that markdown under `## Proof`.
4. Re-run `harness pr`.

Set `[ios] pr_media = "off"` for repos where a media branch isn't wanted.
