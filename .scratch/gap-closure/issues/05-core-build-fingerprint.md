# 05: Proofs bound to a build fingerprint

**What to build:** ADR 0005; roadmap capability 2, done-when 1. A run's build id becomes a **build fingerprint**: a content hash of the built tree, the same whether the files are committed or not, plus any inputs a stack adapter adds through an optional hook. The iOS adapter adds scheme, destination and Xcode version. Checks, proofs, reviews and contract artifacts all follow without changes of their own. There is no path ignore list. Run folders made before the change read as stale.

**Blocked by:** 01 (Green suite on macOS).

**Status:** ready-for-review

- [x] Prove on a dirty tree, commit exactly those changes → `done` still counts the proof
- [x] Change any tracked file → the proof is stale
- [x] iOS: same tree, different destination → stale
- [x] A generic or API run without the hook works unchanged
- [x] Fake build outputs only; no Xcode needed
- [x] Tested through `harness done` on the `Repo` fixture (test point B)
- [ ] `python3 selftest.py` passes
