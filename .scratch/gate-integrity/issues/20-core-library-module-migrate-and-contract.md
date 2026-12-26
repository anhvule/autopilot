# 20: Core library module migrate and contract

**What to build:** Migrate and contract. Siblings and adapters import the core library module, and the handle parameter is removed. Stories 52, 57.

**Blocked by:** 19

**Status:** ready-for-agent

- [ ] Sibling modules import the core library module; no function takes the entry script as an argument
- [ ] Adapters migrate in two batches, generic and iOS first, then API, each green alone
- [ ] Raw `git -C` subprocess calls use the shared git helper
- [ ] The tracker client and the Keychain lookup are written once and used by Autopilot and Tower
- [ ] The re-exports are removed
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped
