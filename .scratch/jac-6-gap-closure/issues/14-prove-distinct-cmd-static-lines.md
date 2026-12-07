# 14: `prove`: one command per item; static proofs cite lines

**What to build:** Gap T12, with T13 as a ride-along (plan Q20). A1 and A2 were proven by the same `-only-testing:SpendlyTests/MonthTotalTests` run, so deleting A2's tests would not fail A2. A3's static note cited `ContentView.swift:45`, and nothing checked it.

1. `prove` refuses a `--cmd` that another item already used at the same build fingerprint, unless the two commands differ in what they select (for example different `-only-testing:` targets).
2. `prove --method static` needs at least one `path:line` in `--note`. Each must exist at the proven build, and the line's text is stored with the proof.

**Blocked by:** None.

**Status:** done

`prove --cmd` is refused when it repeats another item's current proof on the same build, companions included. Commands with `-only-testing:` or `-skip-testing:` are compared by program and targets; chained commands and all others are compared word for word, so `pytest a.py` and `pytest -q a.py` still count as different. A static pass stores each cited line in `cites`. The version is `0.7.13`.

- [x] A second item proven with an identical `--cmd` at the same fingerprint is refused, naming the first item
- [x] Commands with different `-only-testing:` targets are both accepted
- [x] A static proof with no `path:line`, or one that doesn't exist at the build, is refused
- [x] An accepted static proof stores the cited line's text
- [x] `python3 selftest.py` passes
