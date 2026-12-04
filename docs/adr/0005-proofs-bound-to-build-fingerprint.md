# Proofs belong to a build fingerprint, not to HEAD

A run's build id was `HEAD`, plus `-dirty` for uncommitted changes. Checks and proofs recorded that id, and the done checker refused any whose id differed from the final one. So committing a tree that had already been proven threw every proof away, though the code had not changed. On iOS that means another full build and simulator pass for nothing.

## Decision

- The core's build id becomes a **build fingerprint**: a hash of the built tree's contents. A clean tree uses `HEAD^{tree}`; a dirty tree is hashed through a temporary index, so the same files give the same fingerprint whether committed or not.
- A stack adapter may add inputs through an optional `fingerprint_extra(r)` hook. iOS adds scheme, destination, the pinned simulator runtime and Xcode version.
- There is no list of ignored paths. Every tracked file counts.
- Existing run folders with HEAD-based ids are treated as stale; nothing is migrated.

## Considered options

- iOS-only fingerprint: rejected; every stack loses proofs the same way, and two meanings of "build" in one core would confuse the done checker.
- An ignore list (for example `*.md`): rejected; a wrong pattern would keep a stale proof silently, which is worse than an extra rebuild.
