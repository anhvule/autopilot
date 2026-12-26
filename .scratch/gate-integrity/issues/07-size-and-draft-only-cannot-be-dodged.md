# 07: Size and draft only cannot be dodged

**What to build:** The run cannot shrink its own diff or reach the owner's PR actions by another route. Stories 18–19.

**Blocked by:** None (can start immediately)

**Status:** done

- [x] Counted lines read generated-file rules from the base commit; a rule the run added does not lower the count, and the PR names it
- [x] The guard refuses `gh api` and GraphQL calls that mark a PR ready, merge it, or change its base, alongside `gh pr ready` and `gh pr merge`
- [x] Nested Dockerfiles match the built-in Sensitive path list
- [x] Review depth for the dodge cases is `read the diff`
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
