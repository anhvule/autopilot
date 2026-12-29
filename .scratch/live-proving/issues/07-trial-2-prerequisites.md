# 07: What Live trial 2 needs in cosmos-transit-backend

**What to build:** Live trial 2's scenarios need three things the repo does not have. On 2026-12-29 it had no GitHub Actions workflow and no OpenAPI file.

1. **A CI check.** One minimal workflow that runs the repo's tests on a pull request, so a PR can go red. A harness run can build it, as a draft PR the owner merges.
2. **A release branch.** The owner creates it from the commit Render has deployed. The harness never creates a remote branch. `[release] deployed_ref_cmd` and `branch_template` are set in the repo's config.
3. **An Incident.** A real one, if Live trial 1 turned one up. Otherwise a bug planted on a tagged commit that the release branch holds, with the evidence the owner will paste. Probes are used only if the owner adds a key for Render's logs.

The OpenAPI file comes from Live trial 1's spec ticket, once the owner has merged that PR.

**Blocked by:** 05 (Live trial 1).

**Status:** ready-for-human

- [ ] A pull request in the repo runs at least one check
- [ ] The release branch exists, and `deployed_ref_cmd` prints its commit
- [ ] The Incident, its evidence and the commit that carries the bug are written down here
- [ ] The repo has an OpenAPI file on its default branch
