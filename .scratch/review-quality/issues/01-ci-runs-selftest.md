# 01: CI runs the selftest

**What to build:** Every PR to this repo, and every push to `main`, runs `python3 selftest.py` on GitHub Actions. Today it is run by hand, so a checker that other repos rely on can break unnoticed. The scripts import `fcntl`, so Windows is not an option. Start with Ubuntu. If tests fail there only because they need macOS, use a macOS runner rather than skipping them. See review roadmap Q1, and spec stories 1–5.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] A workflow runs `python3 selftest.py` on Python 3.11 for pull requests and pushes to `main`
- [ ] It uses the `pull_request` trigger, `contents: read` permission and no secrets
- [ ] The job needs no model, no API key and no network service beyond checkout and Python setup
- [ ] No test is skipped, loosened or deleted to get it green; a real failure found on the way is fixed or reported to the owner
- [ ] The run sets its own git identity if the tests need one
- [ ] The README says that CI runs the selftest
- [ ] The PR's own run is green, and its link is in the PR body
- [ ] The PR tells the owner how to make the check required on `main`; changing that setting is the owner's step
