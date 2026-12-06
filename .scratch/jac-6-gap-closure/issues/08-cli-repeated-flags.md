# 08: Repeated `--set` adds up; `--touches` takes both forms

**What to build:** Gap G4, with G15 as a ride-along (plan Q20). `bootstrap --set a=… --set b=… --set c=…` keeps only the last `--set` (`bootstrap.py:676`, `nargs="*"` with no `action="extend"`), so JAC-6's typecheck and test commands came out empty. `lane --touches` accepts only a comma list (`harness.py:1910`); space-separated values fail with `unrecognized arguments`.

**Blocked by:** None.

**Status:** done

Repeated `bootstrap --set` flags accumulate (`action="extend"`), and one `--set` with several `section.key=value` arguments still writes each of them. A later `--set` for the same key still overwrites that key. `lane --touches` takes a comma list or separate words. Each word is split on commas, blank pieces are dropped, and a category in `full_if` still forces the full lane. `ui,migration` and `ui migration` print the same `LANE` line. The version is `0.7.7`.

- [x] Three separate `--set` flags all reach the written config
- [x] One `--set a b c` still works
- [x] `lane --touches ui,migration` and `lane --touches ui migration` give the same lane
- [x] `python3 selftest.py` passes — Linux Python 3.12: 610 passed, 11 failed. The 11 are `test_entry_launcher`, which stop in setUp because this machine has no Python older than 3.11 (ticket 01). The new `--set` and `--touches` tests passed.
