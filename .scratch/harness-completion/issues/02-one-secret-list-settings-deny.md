# 02: One secret list drives settings deny

**What to build:** Gap analysis S1, settings side (plan Q13). The guard's secret patterns, plus `[secrets] patterns`, become the only secret list. Bootstrap and hub `init` generate settings deny rules from it: `Read` and `Edit` for every pattern at any depth, `Grep` where Claude Code accepts a path rule for it, and `Bash(<verb> …)` rules for the read verbs the API source lists (cat, less, head, tail, grep, rg, sed, awk, cp, mv, echo, tee, xxd, strings, source and similar). Regenerating keeps the owner's own rules. `harness doctor` fails when any generated rule is missing. So Claude Code refuses these reads even if the guard hook never starts.

First step: check the current Claude Code docs for the permission-rule syntax of `Edit`, `Grep` and `Bash` wildcards, and record what you found in the PR.

**Blocked by:** 01 (Green suite).

**Status:** done

- [x] There is one secret list; the old separate bootstrap deny constant is gone
- [x] Bootstrap on a team repo and a solo repo writes `Read`, `Edit` and `Bash` deny rules for every pattern, including `[secrets] patterns`
- [x] No `Grep` rule. Claude Code accepts `Grep(path)` and never matches a search against it; `Read(path)` covers Grep and Glob. The PR records this
- [x] Re-running bootstrap keeps an owner-added deny rule and replaces generated ones
- [x] Hub `init` writes the same rules
- [x] `doctor` fails when one generated rule is removed from settings, and passes when all are present
- [x] Tested through the bootstrap and hub CLIs (test point C)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 396 tests, 0 failures
