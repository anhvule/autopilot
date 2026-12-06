# 06: Device items get a simulator companion

**What to build:** Gaps T3, G19 and T4, with T5 as a ride-along (plan Q19, Q20). JAC-6's A4 (add an expense → the total updates) was a `device` item proven by nothing but a launch screenshot. An XCUITest could have driven it in the simulator.

1. `agents/plan-reviewer.md`: a `device` item whose behaviour an XCUITest could drive gets a P2 finding unless the plan adds an `e2e` companion. If no simulator test can drive it (camera, push, real hardware), the plan review records that reason on the item.
2. `prove <item> --method e2e --companion` records a companion proof on a `device` item, separate from its device result.
3. `done` refuses a `device` item that is not verified and has no passing companion, unless the plan review recorded the no-simulator reason.
4. `skills/build/references/ios.md` says that an XCUITest run by `xcodebuild test-without-building … -only-testing:<UITests>/<Class>/<test>` is a valid `e2e` proof, and that the UI driver is for exploring screens, not required for proof.
5. Ride-along (T5): `ios.md` names the isolation pattern: a DEBUG-only launch argument for an empty in-memory store, plus a fixed `-AppleLocale`, so a UI test's figures don't depend on the simulator's data or region.

**Blocked by:** None.

**Status:** done

`prove <item> --method e2e --companion --cmd "…"` appends an e2e row with `"companion": true` on a device item. The device result stays the item's proof, and the verify index keeps it not verified (or waived) and shows `companion pass` or `companion fail`. `--companion` on any other method is a usage error; on a non-device item it is a failure; an e2e proof without the flag still counts as relabeling. The log is `verify/<item>-companion-<build>.log`, so it does not replace the item's own proof log.

`done` adds a `device companion` gate. A device item recorded `not-verified` fails that gate unless the latest companion on this build passed, or the latest plan review has an exemption `{"item", "reason"}` for it. A later plan review that omits the exemption drops it. A blank reason, an exemption on a non-device item, an unknown item, or `exemptions` on a code or fresh review is a usage error and writes nothing. A passing companion does not waive a risk item.

`agents/plan-reviewer.md` files a P2 when an XCUITest could drive the device item and the plan has no e2e companion, and records camera, push, and other real hardware in `exemptions` instead of a finding. It keeps those exemptions even when other device items already have companions, and omits `exemptions` only when no device item needs one. `ios.md` says `xcodebuild test-without-building … -only-testing:<UITests>/<Class>/<test>` is a valid e2e proof, that the UI driver is for exploring screens, and names the isolation pattern: a DEBUG-only launch argument for an empty in-memory store, plus a fixed `-AppleLocale`. A `device` pass with no evidence file is refused. The scorecard counts the device result, not the companion row. A device pass that names an evidence file stays the device result and does not need a companion (Q19). The version is `0.7.5`.

- [x] The plan-reviewer file has the device → companion rule and the no-simulator exemption
- [x] `prove --companion` records a companion row on a device item
- [x] `done` exits non-zero on a not-verified device item with no companion and no exemption
- [x] `done` passes with a passing companion, and with a recorded exemption
- [x] `ios.md` has the XCUITest-as-e2e section and the isolation pattern
- [x] **Companion proof** is in CONTEXT.md
- [x] `python3 selftest.py` passes — Linux Python 3.12: 584 passed, 11 failed. The 11 are `test_entry_launcher`, which stop in setUp because this machine has no Python older than 3.11 (ticket 01). `tests/test_companion.py`: 15 passed.
