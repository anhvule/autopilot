#!/usr/bin/env python3
"""Stand-in for `gh pr create|view|edit` and `gh run view|rerun`, backed by the JSON file named in $FAKE_GH_STATE."""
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
    second = bool(state.get("url")) and state["head"] != opt("--head")
    url = f"https://github.com/acme/repo/pull/{2 if second else 1}"
    made = {"url": url, "isDraft": "--draft" in args, "state": "OPEN",
            "body": Path(opt("--body-file")).read_text(), "title": opt("--title"), "bodyFile": opt("--body-file"),
            "base": opt("--base"), "head": opt("--head")}
    state = {**state, "more": {url: made}} if second else {**state, **made}
    print(url)
elif args[:2] == ["pr", "edit"]:
    named()["body"] = Path(opt("--body-file")).read_text()
    named()["bodyFile"] = opt("--body-file")
elif args[:2] == ["pr", "view"]:
    if not state.get("url"):
        sys.exit(1)
    pr = named()
    listed = subprocess.run(["git", "ls-remote", "origin", f"refs/heads/{pr.get('head', '')}"],
                            capture_output=True, text=True).stdout.split()
    print(json.dumps({"headRefOid": listed[0] if listed else "", "headRefName": pr.get("head"),
                      "baseRefName": pr.get("base"), "mergeable": "MERGEABLE", "statusCheckRollup": [], **pr}))
elif args[:2] == ["run", "view"]:
    # `logs` in the state maps a run's id to its failed log.
    if "--log-failed" not in args or args[2] not in state.get("logs", {}):
        sys.exit(f"fake gh: no failed log for run {args[2]}")
    print(state["logs"][args[2]])
elif args[:2] == ["run", "rerun"]:
    if "--failed" not in args or args[2] in state.get("rerun_refused", []):
        sys.exit(f"fake gh: run {args[2]} cannot be rerun")
    state.setdefault("reruns", []).append(args[2])
elif args[:1] == ["api"]:
    # `api` in the state maps a part of the path to the answer: text as it is, anything else as JSON.
    state.setdefault("asked", []).append(args[1])
    found = [answer for part, answer in state.get("api", {}).items() if part in args[1]]
    if not found:
        sys.exit(f"fake gh: HTTP 404 {args[1]}")
    print(found[0] if isinstance(found[0], str) else json.dumps(found[0]))
else:
    sys.exit(f"fake gh: unsupported {args}")
state_path.write_text(json.dumps(state))
