# 08: Repeated `--set` adds up; `--touches` takes both forms

**What to build:** Gap G4, with G15 as a ride-along (plan Q20). `bootstrap --set a=… --set b=… --set c=…` keeps only the last `--set` (`bootstrap.py:676`, `nargs="*"` with no `action="extend"`), so JAC-6's typecheck and test commands came out empty. `lane --touches` accepts only a comma list (`harness.py:1910`); space-separated values fail with `unrecognized arguments`.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] Three separate `--set` flags all reach the written config
- [ ] One `--set a b c` still works
- [ ] `lane --touches ui,migration` and `lane --touches ui migration` give the same lane
- [ ] `python3 selftest.py` passes
