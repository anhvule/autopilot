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


def named():
    """The PR a view or edit is about: the first one at the top level, later ones under `more`."""
    return state.get("more", {}).get(args[2], state)


if args[:2] == ["auth", "status"]:
    sys.exit(0)
elif args[:2] == ["pr", "create"]:
    second = bool(state) and state["head"] != opt("--head")
    url = f"https://github.com/acme/repo/pull/{2 if second else 1}"
    made = {"url": url, "isDraft": "--draft" in args, "state": "OPEN",
            "body": Path(opt("--body-file")).read_text(), "title": opt("--title"), "bodyFile": opt("--body-file"),
            "base": opt("--base"), "head": opt("--head")}
    state = {**state, "more": {url: made}} if second else made
    print(url)
elif args[:2] == ["pr", "edit"]:
    named()["body"] = Path(opt("--body-file")).read_text()
    named()["bodyFile"] = opt("--body-file")
elif args[:2] == ["pr", "view"]:
    if not state:
        sys.exit(1)
    pr = named()
    listed = subprocess.run(["git", "ls-remote", "origin", f"refs/heads/{pr.get('head', '')}"],
                            capture_output=True, text=True).stdout.split()
    print(json.dumps({"headRefOid": listed[0] if listed else "", "headRefName": pr.get("head"),
                      "baseRefName": pr.get("base"), **pr}))
else:
    sys.exit(f"fake gh: unsupported {args}")
state_path.write_text(json.dumps(state))
