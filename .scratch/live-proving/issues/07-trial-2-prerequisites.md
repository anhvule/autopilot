# 07: What Live trial 2 needs in cosmos-transit-backend

**What to build:** Live trial 2's scenarios need three things the repo does not have. On 2026-12-29 it had no GitHub Actions workflow and no OpenAPI file.

1. **A CI check.** One minimal workflow that runs the repo's tests on a pull request, so a PR can go red. A harness run can build it, as a draft PR the owner merges.
2. **A release branch.** The owner creates it: for a real Incident from the commit Render has deployed, for a planted one from the tag below. The harness never creates a remote branch. `[release] deployed_ref_cmd` and `branch_template` are set in the repo's config; for a planted Incident the run gets `--deployed <tag>` instead.
3. **An Incident.** A real one, if Live trial 1 turned one up. Otherwise the owner plants a small, harmless bug on the default branch and tags that commit. It has to be on the default branch too, because the Forward-port's Reproduction must fail there first. The owner writes down the evidence to paste. Probes are used only if the owner adds a key for Render's logs.

**Before anything is merged there:** the repo is public, and `render.yaml` does not say whether Render deploys on a merge. The owner checks that in Render first. If it does, merging the workflow, the OpenAPI file or the planted bug is a deploy, so auto-deploy is switched off for the length of the trial or the bug stays on a route nobody uses.

The OpenAPI file comes from Live trial 1's spec ticket, once the owner has merged that PR.

**Blocked by:** 05 (Live trial 1).

**Status:** ready-for-human

- [ ] A pull request in the repo runs at least one check
- [ ] Whether Render deploys on a merge is written down here, and what was done about it
- [ ] The release branch exists, and `deployed_ref_cmd` or the tag names its commit
- [ ] The Incident, its evidence and the commit that carries the bug are written down here
- [ ] The repo has an OpenAPI file on its default branch
