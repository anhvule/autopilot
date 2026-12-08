# 08: harness-init sets up release and Probe config

**What to build:** When an owner sets up a repo, `harness-init` offers the release settings (deployed-ref command, release branch template) and Probes once, all optional, with defaults suggested by the stack adapter: crash reports for iOS, logs for API.

**Blocked by:** 04, 05

**Status:** done

Bootstrap takes the settings through `--set` (`release.*`, `probes.<name>`; an empty probe value removes it) and refuses a Probe with a bad name or no `{query}` slot. `detect` prints the iOS or API suggestion as a comment. `doctor` adds `probe scripts` only when Probes are declared: it checks the program, and the first script argument of a shell or interpreter, without running anything. The deployed-ref command and branch template are not checked. The version is `0.7.26`.

- [x] Bootstrap accepts the new release and probe settings and writes them to repo config
- [x] Skipping them leaves a config that works, and `doctor --full` still passes
- [x] The iOS and API adapters suggest a probe default; the generic adapter suggests none
- [x] `doctor` reports a declared probe whose script is missing
- [x] The harness-init skill text covers the new questions; `python3 selftest.py` is green — macOS Python 3.12: 843 passed.
