# 24: Verifier rechecks the remaining done gates

**What to build:** Three of the Done checker's gates are still only the run's word: the test count (I6), `[done] extra`, and the adapter's `done_gates`. A run that deletes a failing test passes Verification today. The Verifier decides each of these again from the PR head and the base. Story 61.

**Blocked by:** 08, 09 (its server on the PR head)

**Status:** done

**Decided by the owner, 2026-12-27:** where a contract is read from. A signed copy in the Verification store, as for 23: Autopilot signs it before the run starts, and the owner approves one with a command that refuses inside a run's session. A contract committed on the base counts too. Not the hub's folder: a run can edit that file.

Test count:

- [x] The Verifier counts the tests on the PR head and where the head left the base, with the base's test command and `tests_ran_regex`. A lower count fails Verification and names both numbers
- [x] A drop passes only when `## Removed tests` in the ticket contract covers it, with a reason. The contract is read where the run cannot change it (the base, the hub or the tracker), never from the run folder. When it can only be read from a place the run can write, the removal does not count
- [x] A command that cannot be counted fails, as it does in `done`. A base that cannot be counted is never taken as zero

`[done] extra`:

- [x] Each command from the base's config runs on the PR head, and a non-zero exit fails Verification and names the command

Check commands that need a server:

- [x] A check command that uses `{port}`, `{inspector}` or `{mock_port}` runs against the Verifier's own server, on the PR head and on the base it is compared with. Today it fails Verification, though `references/api.md` tells an API repo to write its test command that way

Adapter gates:

- [x] Each adapter gate says whether the Verifier can decide it again. One that needs only the PR head, the base and the PR is decided again: the API adapter's contract diff, taken from a server on the PR head and never from the run's `verify/contract/`, and the iOS rule that a UI change shows a screenshot in the PR body
- [x] One that rests on a record only the run has (the iOS design review) is listed in the Verification as Run-attested, not passed in silence
- [x] One about the run's own machine state (an armed tx, a simulator claim) stays in `done` alone, and the code says why
- [x] The run's own `done` keeps all of these gates, so a fallible run still hears early

- [x] Selftests perform each bypass: a deleted test, a failing `[done] extra` with a forged claim, and a forged `verify/contract/breaking.txt`. Each fails Verification
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
