#!/usr/bin/env python3
"""Stand-in for the reviewer program. $FAKE_CLAUDE names a JSON file: what each reviewer kind says next.

`{"<kind>": {"findings": [...], "fixed": [...], "exit": 1, "raw": "...", "silent": true, "stdout": "...", ...}}`.
Any other key goes into the output as it is. Every call is appended to `<file>.calls`, one JSON object a line.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

plan_path = Path(os.environ["FAKE_CLAUDE"])
plan = json.loads(plan_path.read_text()) if plan_path.exists() else {}
args = sys.argv[1:]
prompt = args[args.index("-p") + 1]
given = {}
for line in prompt.splitlines():
    name, _, value = line.partition(": ")
    if name in ("ROOT", "RANGE", "OUT", "RUN", "TRIGGERS", "SCHEMA", "CHECKS", "EARLIER"):
        given[name] = value
kind = "security" if "TRIGGERS" in given else "code" if "RUN" in given else "fresh"
says = dict(plan.get(kind, {}))
run = Path(given["RUN"]) if "RUN" in given else None
with open(f"{plan_path}.calls", "a") as f:
    f.write(json.dumps({
        "kind": kind, "args": args, "cwd": os.getcwd(), **given,
        "earlier": json.loads(Path(given["EARLIER"]).read_text()) if "EARLIER" in given else None,
        "checks": Path(given["CHECKS"].split(" (")[0]).read_text() if "CHECKS" in given else None,
        "run_files": sorted(p.name for p in run.iterdir()) if run else None}) + "\n")
exit_code, raw, silent = says.pop("exit", 0), says.pop("raw", None), says.pop("silent", False)
stdout = says.pop("stdout", json.dumps({"is_error": False, "total_cost_usd": 0.25, "usage": {
    "input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 30, "cache_creation_input_tokens": 40}}))
if "bug_in" in says:  # a reviewer that finds the bug when the file it reads holds it
    path, word = says.pop("bug_in")
    text = (Path(given["ROOT"]) / path).read_text().splitlines()
    says["findings"] = [{"severity": "P1", "file": path, "line": n, "summary": f"{word} is wrong"}
                        for n, line in enumerate(text, 1) if word in line]
if not silent:
    head = subprocess.run(["git", "-C", given["ROOT"], "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    out = {"kind": kind, "from": given["RANGE"].split("..")[0], "head": head, "findings": [], **says}
    Path(given["OUT"]).write_text(raw if raw is not None else json.dumps(out))
print(stdout)
sys.exit(exit_code)
