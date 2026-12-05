# 06: Device items get a simulator companion

**What to build:** Gaps T3, G19 and T4, with T5 as a ride-along (plan Q19, Q20). JAC-6's A4 (add an expense → the total updates) was a `device` item proven by nothing but a launch screenshot. An XCUITest could have driven it in the simulator.

1. `agents/plan-reviewer.md`: a `device` item whose behaviour an XCUITest could drive gets a P2 finding unless the plan adds an `e2e` companion. If no simulator test can drive it (camera, push, real hardware), the plan review records that reason on the item.
2. `prove <item> --method e2e --companion` records a companion proof on a `device` item, separate from its device result.
3. `done` refuses a `device` item that is not verified and has no passing companion, unless the plan review recorded the no-simulator reason.
4. `skills/build/references/ios.md` says that an XCUITest run by `xcodebuild test-without-building … -only-testing:<UITests>/<Class>/<test>` is a valid `e2e` proof, and that the UI driver is for exploring screens, not required for proof.
5. Ride-along (T5): `ios.md` names the isolation pattern: a DEBUG-only launch argument for an empty in-memory store, plus a fixed `-AppleLocale`, so a UI test's figures don't depend on the simulator's data or region.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] The plan-reviewer file has the device → companion rule and the no-simulator exemption
- [ ] `prove --companion` records a companion row on a device item
- [ ] `done` exits non-zero on a not-verified device item with no companion and no exemption
- [ ] `done` passes with a passing companion, and with a recorded exemption
- [ ] `ios.md` has the XCUITest-as-e2e section and the isolation pattern
- [ ] **Companion proof** is in CONTEXT.md
- [ ] `python3 selftest.py` passes
