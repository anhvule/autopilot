# 23: Team repo config the run cannot edit

**What to build:** A Team repo commits no harness config, so the Verifier falls back to the main checkout's `.harness/config.toml`, a file the run can edit. One edit swaps every check command, and Verification passes. The Verifier must take a Team repo's config from a copy the owner approved, and never from that file. Story 60.

**Blocked by:** 08

**Status:** ready-for-agent

**Decided by the owner, 2026-12-27:** the approved copy is a signed copy in the Verification store, written by a command that refuses to run inside a run's session. Not the hub's backup: a run can type `harness backup` too, so a snapshot does not show that the owner approved it.

- [ ] An owner command approves the main checkout's current config: it prints what changed since the last approved copy, then stores the new one in the Verification store, keyed by repo, with a keyed hash from the store's key
- [ ] The command refuses inside a run's session, by the same rule as `harness verify`
- [ ] With no config on the base, the Verifier uses the approved copy, and the Verification's `config` says so
- [ ] With no approved copy, or one whose hash does not match, Verification does not pass, and the message names the command to run
- [ ] A main checkout config that differs from the approved copy is not used; the Verification reports the difference
- [ ] `harness-init` on a Team repo and `doctor` say when no copy is approved, or when the approved one is behind
- [ ] A config committed on the base still wins, so a Solo repo needs no approval
- [ ] A selftest performs the bypass: a run on a Team repo edits the check commands in the main checkout, and Verification fails
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
