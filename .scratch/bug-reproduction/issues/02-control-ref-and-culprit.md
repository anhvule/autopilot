# 02: The Reproduction is proven against a control ref, and the diff names the Culprit

**What to build:** Spec slice 2, user stories 5, 6.

**Blocked by:** 01

**Status:** done

- [x] `prove --reproduction --good <ref>` passes only when the check fails on the deployed ref and passes on the control ref
- [x] It can be proven in phase 0, before the Diagnosis gate and before any fix exists: today `prove --reproduction` works only after a go, so the result file says `not-verified` at every gate (ticket 01's known limits). After this ticket the result file at the gate says `proven` and `control: passed` when both halves were seen
- [x] A check that fails on both records "also present"
- [x] The control ref's log is evidence of that ref and not the run's build fingerprint
- [x] The Diagnosis names the Culprit with citations, or says the diff did not settle it
- [x] `python3 selftest.py` is green (put together from two runs: see Shown by)

## Decided

- **`--good` runs the check on two refs and never on the run's tree:** the deployed ref first, where it must fail, then the control ref, where it must pass. When it does not fail on the deployed ref, the control ref is not run.
- **It is for phase 0 only.** After a go or a stop it is refused. A fix still owes `prove --reproduction` without `--good` on its own tree, and `done` asks for it as before.
- **Phase 0 has no `intent.md`,** so the item is always `A1`, the contract's first, and `--method` says how it runs.
- **The rows are in `verify/control.jsonl`,** a gate file of its own. They hold both commits and both logs, and no build fingerprint. They are no Proof of an acceptance item.
- **`also present`** is the result when the check fails on both. The command exits 0. `result.json` then has `control: failed`, `reproduction: not-verified`, and "also present on <ref>" in `notes`. When a half could not be run at all (setup, a missing import, 0 tests), `control` is `not-run`.
- **The last try counts,** and only for the deployed ref it ran on. A redirect asks for it again, because that Diagnosis was sent back.
- **`## Culprit` in the Diagnosis.** Once both halves were seen, `harness diagnosis <T> check` wants either claims that each cite a `path:line` of a file in the diff between the two refs, or `The diff did not settle it: <why>`. The line may be from either side, so a removed line can be cited. The `Culprit:` line with the PR stays optional and still makes the Escape. Both are in `suspect`.
- **ROOT must be clean before the gate** when a control ref was tried. A go on a Hotfix refuses a tree with uncommitted files, and the owner would have been the first to see that. The run keeps the check in `evidence/` until the go.

## What differs

- `## Culprit` is described in `references/investigate.md`, not in `run-files.md`, which this ticket may not edit.
- CONTEXT.md had no Culprit, though the spec names it as vocabulary. It has Control ref and Culprit now.

## Shown by

- `tests/test_control_ref.py`, 20 tests on a real git repo with three refs. They were committed first and failed because there was no `--good`.
- Each safety was taken out once in a copy, 16 in all, and a test failed for each.
- The full suite on macOS: 1932 tests, all green but one in `test_api`, `test_a_health_that_is_no_path_fails_the_start_and_leaves_no_server`. It failed again when run by itself on the default ports. That is the test bead ap-a48 names, and another worker's suite was using the shared port range. All 167 tests of `test_api` then passed with port ranges of their own (`HARNESS_API_BASE_PORT`). So no single full run was green. This ticket changes nothing in the API adapter.
- Version 0.7.97, after the merge with ticket 05, which took 0.7.96.

## Known limits

- **"Also present" can be wrong.** A check that fails on the control ref for another reason, such as a function that did not exist yet, looks the same to the script. Both logs are named, and the run is told to read them.
- The citation is checked against the files of the diff, not against its changed lines. The cold read judges whether the claim is right.
- The Verifier does not run the control ref again: like the failure on the deployed ref, it is the run's word.
- The check's file is not bound to the row: one changed after the proof does not ask for it again. The fix's own proof is made fresh.
- The simulator pin applies through the adapter as for the deployed ref. No iOS run was made, and no live run with an agent, Jira or Roci.
- The bisect of user story 6 is ticket 04.
