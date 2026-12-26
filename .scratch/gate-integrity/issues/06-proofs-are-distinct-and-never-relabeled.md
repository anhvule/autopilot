# 06: Proofs are distinct and never relabeled

**What to build:** Each Acceptance item rests on its own Proof, and the PR prints what the index says. Stories 15–17.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Two Proofs whose commands select the same tests are refused as the same command, whatever flags differ; the adapter supplies the reduction where it can
- [ ] An `api` Proof records the calls it made, and one with none is refused
- [ ] `--evidence` must be a file under the run's verify folder written on the current Build fingerprint
- [ ] The PR body checker fails when `## Proof` prints PASS for an item the index holds as not verified or WAIVED
- [ ] A static Proof still cites the lines it read
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
