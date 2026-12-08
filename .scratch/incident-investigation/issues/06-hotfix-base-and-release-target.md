# 06: Hotfix base and release-branch target

**What to build:** The Diagnosis proposes main or the deployed ref as base (main when main still has the bug and the next release is soon enough), and the owner confirms at the gate. A Hotfix cuts its branch from the deployed ref and opens a draft PR against the release branch named by config.

**Blocked by:** 04

**Status:** done

The Diagnosis proposes with a `Base: main|hotfix` line (none means main), and `owner <T> go [--base …]` confirms it as `base_kind`. `skills/build/scripts/hotfix.py` moves the worktree to `hotfix/<T>` at the deployed sha and resolves the target from `[release] branch_template` (`{ref}`, `{version}`, `{major}`, `{minor}` of the deployed ref's name, so a bare sha cannot fill them) or `init --release-branch`. `pr` re-reads the remote, and also asks when the branch lacks the deployed commit. Diagnosis `file:line` citations are still checked in the main-based worktree, even for a Hotfix. `done` does not yet require a Forward-port (07). The version is `0.7.24`.

- [x] The gate records the confirmed base choice in the run state
- [x] A Hotfix branch `hotfix/<T>` starts at the deployed sha
- [x] The draft PR targets the release branch from an optional branch template; when that branch does not exist on the remote, the run asks a blocking question
- [x] The run never creates or pushes a release branch
- [x] A main-based fix behaves as an ordinary run
- [x] Selftests use a fake `gh`; `python3 selftest.py` is green — macOS Python 3.12: 822 passed.
