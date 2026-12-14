# 09: Security reviewer on risky changes

**What to build:** A change that could open a security hole is read by an agent whose only job is to find it. A new `security-reviewer` is required when the intent declares any Risk area, or the diff touches a Sensitive path, in either lane. The script decides, so the run cannot skip it. It is one of the required reviewers of a Review round, so the delta rule, the HEAD rule and the round cap apply to it like any other. See review roadmap Q3, and spec stories 59–66, 68 and 69.

**Blocked by:** 02 (Sensitive paths), 04 (full eval set and baseline), 05 (every required reviewer covers HEAD)

**Status:** ready-for-agent

- [ ] The agent starts cold and gets the worktree, the range, the triggers that fired and an output path; it uses the code reviewer's model and effort
- [ ] It hunts for: missing or wrong authentication and authorization, injection, secrets in code, logs or errors, unsafe handling of input, files and URLs, weak crypto or token handling, and weakened CI, release or permission settings
- [ ] It disproves before filing, and each finding names who can do what, and how
- [ ] It files no style, hardening-only or "consider adding" findings
- [ ] It never opens a secret file, and never copies a secret value into a finding; it names the file and line
- [ ] `review record` accepts kind `security`, under the same HEAD, range and severity rules as `code`
- [ ] `done` fails when a trigger fired and no security review covers HEAD, naming the trigger
- [ ] With no trigger, nothing is required and nothing changes
- [ ] A trigger that first fires in a later commit requires a security review of the whole diff, not just the delta
- [ ] The list of reviewers and ranges that `review` status prints includes the security reviewer when a trigger fired, and names the trigger
- [ ] The eval set gains three planted security bugs: a missing ownership check, an injection, and a token written to a log; the new reviewer is scored on them and the clean cases, and its score is committed; ask the owner before running it
- [ ] The build skill covers the dispatch, including running it without the plugin; the README and `docs/REPO_OVERVIEW.md` list the agent
- [ ] The scorecard counts its findings and rejections like the other reviewers
- [ ] Selftests cover each trigger in the quick lane, no trigger, a late trigger and a stale security review; `python3 selftest.py` passes; plugin version bumped
