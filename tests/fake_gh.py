#!/usr/bin/env python3
"""Stand-in for `gh pr create|view|edit`, backed by the JSON file named in $FAKE_GH_STATE."""
import json
import os
import subprocess
import sys
from pathlib import Path

state_path = Path(os.environ["FAKE_GH_STATE"])
state = json.loads(state_path.read_text()) if state_path.exists() else {}
args = sys.argv[1:]


def opt(name):
    return args[args.index(name) + 1] if name in args else None


if args[:2] == ["auth", "status"]:
    sys.exit(0)
elif args[:2] == ["pr", "create"]:
    url = "https://github.com/acme/repo/pull/1"
    state = {"url": url, "isDraft": "--draft" in args, "state": "OPEN",
             "body": Path(opt("--body-file")).read_text(), "title": opt("--title"), "bodyFile": opt("--body-file"),
             "base": opt("--base"), "head": opt("--head")}
    print(url)
elif args[:2] == ["pr", "edit"]:
    state["body"] = Path(opt("--body-file")).read_text()
    state["bodyFile"] = opt("--body-file")
elif args[:2] == ["pr", "view"]:
    if not state:
        sys.exit(1)
    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    print(json.dumps({**state, "headRefOid": head}))
else:
    sys.exit(f"fake gh: unsupported {args}")
state_path.write_text(json.dumps(state))
