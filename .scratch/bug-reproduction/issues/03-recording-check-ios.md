# 03: On iOS a script checks a crash's recording against the Incident

**What to build:** Spec slice 3, user stories 7, 8.

**Blocked by:** 01

**Status:** done

- [x] A crash log inside the recording with matching frames passes
- [x] One outside the recording, or with other frames, does not; other frames are reported as a different Incident
- [x] The Proof is listed as vouched by the run, with the script's output
- [x] `python3 selftest.py` is green

## Decided

- **The harness makes the recording.** `harness ios record <start|stop> <T>` runs `simctl io recordVideo` on the simulator the run claimed, and keeps when it began and ended. A film the run made itself would leave the span to the run's word.
- **The check** is `harness ios record check <T> --crash <.ips> --incident <file in evidence/>`. It passes when the crash log names the recorded simulator, its time is inside the span, and the top 3 frames of the app's own code are the Incident's (fewer when the Incident's log has fewer).
- **The app's own code** is every image inside the app's bundle, less the Swift runtime and test bundles. `Demo.debug.dylib` counts as `Demo`. Left out: compiler thunks, `main`, `specialized` and `@objc` in front of a name, line numbers.
- **What cannot be compared is a FAIL that says why**, and not a different Incident: no symbols, no frame of the app, or a log that cannot be read.
- **The Incident's log** is Apple's `.ips`, or text with frames as Apple and Crashlytics write them. It has to be in `evidence/`, and may not be a crash this run recorded.
- **The Proof** is a `[sim]` Reproduction: `prove --method sim --reproduction --result pass --evidence <the same steps on this build>`. Its deployed half is the recording check, and it is refused unless the last check passed for this deployed ref. It is Run-attested as every `sim` Proof is, and `prove`, the verify index and the Verification name the file with the script's output.
- **The files** are `evidence/recording-<n>.mov`, `.ips` and `.txt`, so a Diagnosis can cite them and `result.json` lists them. `tried` in `result.json` ends with the script's one-line answer. Its keys are unchanged.
- **`verify/recording.json`** is the record, and a gate file. Only the last recording counts.

## What differs

- The adapter protocol has one new hook, `recorded_crash`. Another stack gives none, and there a `[sim]` Reproduction is refused as before.
- `record start` takes `--display`, because a device with two screens refuses to record without it. The live try found that.

## Shown by

- `tests/test_recording.py`, committed first; it failed because there was no such command. `AdapterFiles` in `tests/test_gate_guard.py` lists the new gate file.
- 12 safeties were taken out once each in a copy, and a test failed for each. One had no test at first; it has one now.
- A live try on 2026-12-31 with a small app on a throwaway iOS simulator, with real `simctl` and a real crash log. The right frames passed, and the same crash against other frames was a different Incident. Two earlier tries crashed in UIKit by accident, and the check refused both.
- The full suite: 1935 tests, OK, on macOS. Version 0.7.98, after the merge with tickets 05 and 02, which took 0.7.96 and 0.7.97. In an earlier full run `test_api.HealthWait` failed once on the shared API ports (ap-a48); it passed by itself and in the last full run.

## Known limits

- **Nothing makes a run record a crash.** The instructions ask for it. A crash proven with a `unit` or `e2e` command needs no recording.
- **Which commit the crashed build came from is the run's word.** A crash log does not say.
- The Incident's log in another shape, such as Sentry's JSON, cannot be read, so the check fails and says so.
- A release build may inline a function that a debug build shows, and then the same crash reads as a different Incident.
- `reproduction` still says `not-verified` at the gate, as for every Reproduction until ticket 02. The recording's answer is in `tried`.
- A Forward-port has no `[sim]` Reproduction: record it `not-verified` there.
- `references/run-files.md` does not describe the new files, because WORKER.md closes it to this ticket.
