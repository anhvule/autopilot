# 04: Hub-backed harness backups

**What to build:** Gap analysis S6 (plan Q14). When a repo has a hub (`[hub] tasks_dir` set), `harness backup` writes its snapshot to the hub's `backups/<repo>/<date>/`, commits it in the hub, and pushes when the hub has a remote. The hub does not ignore that folder. Hash-skip, the manifest, and the secret-name and secret-content refusals stay as they are. `retro` takes a snapshot before and after it applies changes. `restore` reads the latest dated snapshot by default and is still a dry run without `--apply`. `doctor` warns when the hub has no remote. `--dest` still overrides.

**Blocked by:** 01 (Green suite).

**Status:** ready-for-agent

- [ ] With a hub configured, `backup` creates a dated snapshot folder and one hub commit
- [ ] With a bare git remote on the hub, the commit is pushed
- [ ] A second `backup` with no changes creates no folder and no commit
- [ ] A secret file or secret-looking content still refuses the snapshot
- [ ] `retro` applying a change leaves a snapshot before and one after
- [ ] `restore` with no argument dry-runs the latest snapshot
- [ ] `doctor` warns on a hub with no remote
- [ ] Without a hub, behaviour is unchanged
- [ ] Tested through the bootstrap and backup CLI (test point C)
- [ ] `python3 selftest.py` passes
