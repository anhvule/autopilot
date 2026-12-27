"""Whether a CI run's pass counts as the Verifier's own checks and replay (ADR 0007).

A run can push any commit, open any PR and edit its body. So a pass counts only when the workflow that ran is the
base's own, on this head, for this PR's base, with the config and the Proofs the Verifier itself would use. In every
other case the Verifier runs the checks and the replay itself, so a "no" here costs time and never a delivery.

Not seen here: the PR's own code runs inside the CI job, as it does on the owner's machine, and could tamper with it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import NamedTuple

import ci_proofs
import ci_workflow
import core
import replay

MARK = "HARNESS-CI "
GOOD = (replay.PASS, "KNOWN-RED")
WAIT, POLL, START = 30 * 60, 15, 60  # seconds: for a run that is going, between two looks, for one to start


def config_digest(main: Path, base_sha: str) -> str:
    """The base's config as it is written, or '' when it has none."""
    shown = core.git_run(main, "show", f"{base_sha}:{core.CONFIG_PATH}")
    return "" if shown.returncode else hashlib.sha256(shown.stdout.encode()).hexdigest()


class Pass(NamedTuple):
    """A CI run whose pass counts, and the line it ended with."""
    url: str
    record: dict

    def proofs(self, claimed: core.Run, c: core.Run, claims: replay.Claims) -> dict[str, dict]:
        """The rows CI has replayed, by name: those whose Proof is still the one CI saw.

        A static Proof is not among them. CI knows which line it cites, and not what the run read there.
        """
        redact, out = core.adapter_redact(core.adapter(c), c) or (lambda text: text), {}
        areas = {it["id"]: it["areas"] for it in claims.items}
        for row in ci_proofs.rows(claimed, claims, c.config):
            name = ci_proofs.name(row)
            if row.get("cmd") and row["method"] != "static" and self.record["proofs"].get(name) == ci_proofs.digest(row):
                out[name] = {"item": row["item"], "method": row["method"], "areas": areas[row["item"]],
                             "result": replay.PASS, "why": "", "log": "", "cmd": redact(row["cmd"]), "ci": True,
                             **({"companion": True} if row.get("companion") else {})}
        return out

    def found(self, config: dict) -> dict:
        """The Verification's `checks`, `test_count` and `extra`."""
        checks = [{"name": name, "cmd": config["commands"][name].strip().replace("{files}", ""), "result": result,
                   "why": "", "log": "", "ci": True, **({} if ran is None else {"tests_ran": ran})}
                  for name, result, ran in self.record["checks"]]
        extra = [{"cmd": cmd, "exit": 0, "log": "", "result": replay.PASS} for cmd in config["done"].get("extra", [])]
        return {"checks": checks, "test_count": self.record["tests"], "extra": extra}

    def gates(self) -> list[dict]:
        return [{"gate": name, "result": result, "why": ""} for name, result in self.record["gates"]]


# ---------------------------------------------------------------- the line CI ends with

def line(record: dict) -> str:
    return MARK + json.dumps(record, sort_keys=True, separators=(",", ":"))


def parse(log: str) -> dict | None:
    """The one result line in a job's log. None when there is none, or more than one."""
    found = re.findall(rf"(?m)^(?:\ufeff?\d{{4}}-\S+Z )?{MARK}(\{{.*\}})\s*$", log)
    try:
        record = json.loads(found[0]) if len(found) == 1 else None
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def record_problem(record: dict | None, wanted: dict, config: dict) -> str:
    """Why the result line does not say what the Verifier needs, or ''."""
    if not record:
        return "its log has no single result line"
    for key, what in (("head", "PR head"), ("base", "base branch"), ("fork", "commit where the PR left the base"),
                      ("config", f"{core.CONFIG_PATH} on the base")):
        if record.get(key) != wanted[key]:
            return f"it was about another {what}"
    names = [name for name in ("typecheck", "lint", "test") if (config["commands"].get(name) or "").strip()]
    try:
        good = ([name for name, _, _ in record["checks"]] == names and names
                and all(result in GOOD for _, result, _ in record["checks"])
                and record["extra"] == [replay.PASS] * len(config["done"].get("extra", []))
                and all(result == replay.PASS and isinstance(name, str) for name, result in record["gates"])
                and set(record["tests"]) == {"head", "base"} and isinstance(record["proofs"], dict)
                and isinstance(record["harness"], str))
    except (KeyError, TypeError, ValueError):
        good = False
    return "" if good else "its result line does not cover the base's checks"


# ---------------------------------------------------------------- finding it on GitHub

class _GitHub:
    """Read-only calls about one repo. `core.Fail` when one does not answer."""

    def __init__(self, main: Path, host: str, repo: str):
        self.main, self.host, self.repo = main, host, repo

    def text(self, path: str, *args: str) -> str:
        p = core.gh("api", f"repos/{self.repo}/{path}", "--hostname", self.host, *args, cwd=self.main)
        if p.returncode:
            raise core.Fail(f"GitHub did not answer about {path.split('?')[0]}")
        return p.stdout

    def json(self, path: str) -> dict:
        try:
            return json.loads(self.text(path))
        except ValueError:
            raise core.Fail(f"GitHub's answer about {path.split('?')[0]} cannot be read")


def _latest_run(github: _GitHub, head: str, branch: str) -> dict:
    """The newest run of the workflow on this head, once it has ended. An older pass never stands in for it."""
    began, limit = time.monotonic(), float(os.environ.get("HARNESS_CI_WAIT", WAIT))
    told = False
    while True:
        runs = github.json(f"actions/workflows/{Path(ci_workflow.PATH).name}/runs?head_sha={head}&event=pull_request"
                           "&per_page=100")["workflow_runs"]
        mine = [run for run in runs if run["head_sha"] == head and run["head_branch"] == branch
                and run["event"] == "pull_request" and run["path"].split("@")[0] == ci_workflow.PATH
                and (run.get("head_repository") or {}).get("full_name", "").lower() == github.repo.lower()]
        newest = max(mine, key=lambda run: run["id"], default=None)
        if newest and newest["status"] == "completed":
            return newest
        waited = time.monotonic() - began
        if waited >= (limit if newest else min(START, limit)):
            raise core.Fail("its run has not ended" if newest else "it has no run for this head")
        if newest and not told:
            told = True
            print(f"WAITING for CI on {head[:12]}, up to {limit / 60:.0f} minutes: {newest['html_url']}", flush=True)
        time.sleep(min(POLL, limit))


def find(main: Path, config: dict, pr: dict, base: str, base_sha: str) -> tuple[Pass | None, str]:
    """The CI run whose pass counts for this PR head. Otherwise why none does, or '' when the base has no workflow."""
    head, branch = pr["headRefOid"], pr["headRefName"]

    def blob(commit: str) -> str:
        return core.git(main, "rev-parse", "--verify", "--quiet", f"{commit}:{ci_workflow.PATH}", check=False)

    if not blob(base_sha):
        return None, ""
    if blob(head) != blob(base_sha):
        return None, f"{ci_workflow.PATH} on the PR is not the base's"
    if pr["baseRefName"] != base:
        return None, f"the PR targets {pr['baseRefName']}, and not {base}"
    if not config_digest(main, base_sha):
        return None, f"{base} has no {core.CONFIG_PATH}, so CI has nothing to check with"
    host, repo = ci_workflow.slug(core.git(main, "config", "--get", f"remote.{config['repo']['remote']}.url", check=False))
    number = re.fullmatch(rf"https://{re.escape(host)}/{re.escape(repo)}/pull/(\d+)", pr["url"], re.I) if repo else None
    if not number:
        return None, "the PR is not in the repo the remote names"
    github = _GitHub(main, host, repo)
    try:
        # The workflow comes from the merge of the head and the PR's base. A PR that once had another base, or a second
        # PR from the same branch, may have run another version of it on this same head.
        bases = github.text(f"pulls?head={repo.split('/')[0]}:{branch}&state=all&per_page=100", "--jq", ".[].base.ref").split()
        if set(bases) != {base}:
            return None, f"{branch} has a PR onto another branch too"
        events = github.text(f"issues/{number[1]}/events?per_page=100", "--paginate", "--jq", ".[].event").split()
        if any("base" in event for event in events):
            return None, "the PR's base was changed"
        run = _latest_run(github, head, branch)
        if run["conclusion"] != "success":
            return None, f"it ended with {run['conclusion']}: {run['html_url']}"
        jobs = github.json(f"actions/runs/{run['id']}/jobs?filter=latest")["jobs"]
        if [job["name"] for job in jobs] != [ci_workflow.JOB] or jobs[0]["conclusion"] != "success":
            return None, "its jobs are not the workflow's"
        if jobs[0].get("runner_group_name") != "GitHub Actions":
            return None, "it did not run on a GitHub-hosted runner"
        record = parse(github.text(f"actions/jobs/{jobs[0]['id']}/logs"))
    except core.Fail as e:
        return None, str(e)
    except (KeyError, TypeError, IndexError, AttributeError):
        return None, "GitHub's answer about the run cannot be read"
    why = record_problem(record, {"head": head, "base": base, "fork": core.git(main, "merge-base", head, base_sha),
                                  "config": config_digest(main, base_sha)}, config)
    return (None, why) if why else (Pass(run["html_url"], record), "")
