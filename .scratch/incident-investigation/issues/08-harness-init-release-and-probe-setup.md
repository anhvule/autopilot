# 08: harness-init sets up release and Probe config

**What to build:** When an owner sets up a repo, `harness-init` offers the release settings (deployed-ref command, release branch template) and Probes once, all optional, with defaults suggested by the stack adapter: crash reports for iOS, logs for API.

**Blocked by:** 04, 05

**Status:** ready-for-agent

- [ ] Bootstrap accepts the new release and probe settings and writes them to repo config
- [ ] Skipping them leaves a config that works, and `doctor --full` still passes
- [ ] The iOS and API adapters suggest a probe default; the generic adapter suggests none
- [ ] `doctor` reports a declared probe whose script is missing
- [ ] The harness-init skill text covers the new questions; `python3 selftest.py` is green
