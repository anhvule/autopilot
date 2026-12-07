# 06: Hotfix base and release-branch target

**What to build:** The Diagnosis proposes main or the deployed ref as base (main when main still has the bug and the next release is soon enough), and the owner confirms at the gate. A Hotfix cuts its branch from the deployed ref and opens a draft PR against the release branch named by config.

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] The gate records the confirmed base choice in the run state
- [ ] A Hotfix branch `hotfix/<T>` starts at the deployed sha
- [ ] The draft PR targets the release branch from an optional branch template; when that branch does not exist on the remote, the run asks a blocking question
- [ ] The run never creates or pushes a release branch
- [ ] A main-based fix behaves as an ordinary run
- [ ] Selftests use a fake `gh`; `python3 selftest.py` is green
