# 08: Verifier rechecks the pr head

**What to build:** Tracer bullet for ADR 0007. A run's `done` is a claim. `harness verify <T>`, started outside the run, checks out the PR head into a fresh worktree, runs the repo's checks from the base's config, and writes a Verification where the run cannot. Autopilot marks a ticket delivered only on a passing Verification. Stories 22–28.

**Blocked by:** 02

**Status:** needs-triage

- [ ] `harness verify <T>` refuses to run inside a run's session
- [ ] It reads the claim from the run folder but takes the tree from the PR head and the check commands from the base
- [ ] A Verification is stored under the owner's home, keyed by repo, ticket and PR head, with a keyed hash
- [ ] `done` exit 0 sets a `claimed-done` state; only a passing Verification sets delivered
- [ ] Autopilot runs the Verifier when a run claims done, and its Ledger moves to delivered only on a pass
- [ ] A run that forged its checks result and set its own status fails Verification, in a selftest
- [ ] Verifier, Verification and the changed meaning of delivered are added to `CONTEXT.md`; ADR 0007 moves to accepted
- [ ] The build skill tells the run that `done` is a claim
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
