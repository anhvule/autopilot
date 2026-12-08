# 07: harness-init offers docs config and doctor checks it

**What to build:** Setting up the docs pass is one confirmation, and a typo can't silently switch it off. `harness-init` offers the docs section with suggested watch rules from what repo inspection found (for example an OpenAPI file, a CLI's README section, a public schema folder), and writes it only on the owner's yes. `doctor` fails when a watched glob matches no file at base or a doc path doesn't exist. See roadmap capability D and spec stories 43–44.

**Blocked by:** 06 (docs pass gate)

**Status:** ready-for-agent

- [ ] Repo inspection reports candidate watch rules when it finds docs next to public surfaces
- [ ] `harness-init` offers them and writes the section only after the owner agrees
- [ ] `doctor` fails on a glob that matches nothing at base, naming it
- [ ] `doctor` fails on a doc path that does not exist, naming it
- [ ] A repo with no docs section passes `doctor` as before
- [ ] Selftests cover suggestion, both doctor failures and the absent section; `python3 selftest.py` passes; plugin version bumped
