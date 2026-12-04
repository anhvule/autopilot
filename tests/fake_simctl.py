#!/usr/bin/env python3
"""Stand-in for `xcrun simctl list|create|boot|shutdown|delete`, backed by $FAKE_SIMCTL_STATE."""
import json
import os
import sys
import uuid
from pathlib import Path

state_path = Path(os.environ["FAKE_SIMCTL_STATE"])
state = json.loads(state_path.read_text()) if state_path.exists() else {"devices": {}, "calls": []}
args = sys.argv[1:]
state["calls"].append(args)
RT = "com.apple.CoreSimulator.SimRuntime.iOS-26-5"

if args[:2] == ["list", "runtimes"]:
    print(json.dumps({"runtimes": [
        {"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-18-0", "version": "18.0", "isAvailable": True,
         "supportedDeviceTypes": [{"name": "iPhone 16", "identifier": "t.iPhone-16", "productFamily": "iPhone"}]},
        {"identifier": RT, "version": "26.5", "isAvailable": True, "supportedDeviceTypes": [
            {"name": "iPad Pro", "identifier": "t.iPad-Pro", "productFamily": "iPad"},
            {"name": "iPhone 17e", "identifier": "t.iPhone-17e", "productFamily": "iPhone"},
            {"name": "iPhone 17 Pro", "identifier": "t.iPhone-17-Pro", "productFamily": "iPhone"}]}]}))
elif args[:2] == ["list", "devices"]:
    # Real simctl groups by runtime id and does not put that id on the device.
    grouped: dict = {}
    for udid, dev in state["devices"].items():
        grouped.setdefault(dev["runtime"], []).append(
            {"udid": udid, "name": dev["name"], "state": dev["state"]})
    print(json.dumps({"devices": grouped}))
elif args[0] == "create":
    udid = str(uuid.uuid4()).upper()
    state["devices"][udid] = {"name": args[1], "type": args[2], "runtime": args[3], "state": "Shutdown"}
    print(udid)
elif args[0] in ("boot", "shutdown"):
    if args[1] in state["devices"]:
        state["devices"][args[1]]["state"] = "Booted" if args[0] == "boot" else "Shutdown"
elif args[0] == "delete":
    state["devices"].pop(args[1], None)
else:
    sys.exit(f"fake simctl: unsupported {args}")
state_path.write_text(json.dumps(state))
