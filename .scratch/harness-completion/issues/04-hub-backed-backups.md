# 04: Hub-backed harness backups

**What to build:** Gap analysis S6 (plan Q14). When a repo has a hub (`[hub] tasks_dir` set), `harness backup` writes its snapshot to the hub's `backups/<repo>/<date>/`, commits it in the hub, and pushes when the hub has a remote. The hub does not ignore that folder. Hash-skip, the manifest, and the secret-name and secret-content refusals stay as they are. `retro` takes a snapshot before and after it applies changes. `restore` reads the latest dated snapshot by default and is still a dry run without `--apply`. `doctor` warns when the hub has no remote. `--dest` still overrides.

**Blocked by:** 01 (Green suite).

**Status:** done

- [x] With a hub configured, `backup` creates a dated snapshot folder and one hub commit
- [x] With a bare git remote on the hub, the commit is pushed
- [x] A second `backup` with no changes creates no folder and no commit
- [x] A secret file or secret-looking content still refuses the snapshot
- [x] `retro` applying a change leaves a snapshot before and one after
- [x] `restore` with no argument dry-runs the latest snapshot
- [x] `doctor` warns on a hub with no remote
- [x] Without a hub, behaviour is unchanged
- [x] Tested through the bootstrap and backup CLI (test point C)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 433 tests, 0 failures
