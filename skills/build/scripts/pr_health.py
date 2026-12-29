"""PR health: what GitHub says about a PR's checks and whether it merges.

Autopilot watches delivered PRs with it, and the `--ci` build mode asks it whether there is something to fix.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import core

GREEN, RED, CONFLICTED, PENDING = "green", "red", "conflicted", "pending"
FIELDS = "state,headRefOid,baseRefName,mergeable,statusCheckRollup"
FAILED = {"FAILURE", "TIMED_OUT", "STARTUP_FAILURE", "ERROR"}
PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}  # any other one has not said yet: still running, cancelled, or waiting
RUNNING = {"", "PENDING", "EXPECTED"}  # of those, the ones that will still say


def outcome(check: dict) -> str:
    """A check run has a `conclusion` once it is finished. A commit status has a `state`."""
    return str(check.get("conclusion") or check.get("state") or "").upper()


def summarize(data: dict) -> dict:
    """Any failed check makes it red, required or not, whatever the others still do. A conflict comes before red:
    GitHub runs no new checks on a PR that conflicts, so the conflict has to go first."""
    checks = data.get("statusCheckRollup") or []
    failing = sorted({c.get("name") or c.get("context") or "check" for c in checks if outcome(c) in FAILED})
    if data.get("mergeable") == "CONFLICTING":
        health = CONFLICTED
    elif failing:
        health = RED
    elif data.get("mergeable") != "MERGEABLE" or any(outcome(c) not in PASSED for c in checks):
        health = PENDING  # nothing says yet that it is green
    else:
        health = GREEN
    return {"health": health, "failing": failing, "state": data.get("state") or "", "head": data.get("headRefOid") or "",
            "base": data.get("baseRefName") or "", "checks": len(checks), "running": sum(outcome(c) in RUNNING for c in checks)}


def read(root: Path, pr: str) -> dict | None:
    """What `summarize` gives, or None when GitHub cannot be read now. No checks (`checks` 0) reads as green:
    a repo may have none, and right after a push they are not there yet."""
    try:
        p = core.gh("pr", "view", pr, "--json", FIELDS, cwd=root)
        return summarize(json.loads(p.stdout)) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
