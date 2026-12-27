# 12: Ci runs the model free verifier

**What to build:** A PR shows a check the owner did not start. A workflow the harness can install runs the Verifier's checks and Proof replay, with no model, key or secret. Story 29.

**Blocked by:** 09

**Status:** done

**Decided by the owner, 2026-12-27:**

- A repo with no config on the base (a Team repo) is not offered the workflow. When the workflow is there anyway, the job fails and says that nothing was checked. The Verifier on the owner's machine does everything there.
- The Proof rows reach CI in a hidden block of the PR body: item, method, replay command and cited lines, and no output, note or evidence. A command that looks like it holds a secret is left out, and the Verifier replays that item itself. CI's log shows results only.
- A pass counts only when the workflow is the base's, unchanged, with the harness pinned to a commit and the commands from the base's config, and the PR head, the base and the Proof rows match. Otherwise the Verifier runs its own checks and replay.

- [x] `harness-init` offers the workflow and writes it only on yes
- [x] The workflow runs checks and replay on the PR head and fails when either fails
- [x] It needs no secret and prints no evidence that could hold one
- [x] The Verifier treats a passing CI run on the same head as its checks and replay result, and still dispatches reviewers itself
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
