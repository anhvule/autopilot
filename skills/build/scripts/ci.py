"""`harness ci`: the part of the Verifier that needs no model, run by the workflow in `ci_workflow.py` (ADR 0007).

It has no run folder, no Verification store, no key and no secret. The config is the base's, the tree is the PR head,
and the Proofs are the ones the PR lists. What a command printed never goes into the log, because it could hold a
secret: only results do. A pass ends with one line that `ci_pass.py` reads.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import tempfile
from pathlib import Path

import ci_pass
import ci_proofs
import core
import hotfix
import recheck
import replay
import verifier

REMOTE = "origin"
# Reasons the harness words itself. Anything else may quote a command or its output.
PLAIN = re.compile(r"exit -?\d+|0 tests ran|its command checks nothing|the run itself recorded a failure")


def run_key(branch: str, prefix: str) -> str:
    """The run a branch belongs to, or ''."""
    for start in (prefix, "hotfix/"):
        name = branch[len(start):] if branch.startswith(start) else ""
        if re.fullmatch(r"[A-Za-z0-9-]+", name):
            return name.upper() if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*-\d+", name) else name
    return ""


def tip(main: Path, branch: str) -> str:
    sha = core.git(main, "rev-parse", "--verify", "--quiet", f"refs/remotes/{REMOTE}/{branch}", check=False)
    if not sha:
        raise core.Usage(f"{REMOTE}/{branch} is not in this checkout: the workflow needs `fetch-depth: 0`")
    return sha


def why(row: dict) -> str:
    if not row.get("why"):
        return ""
    return f": {row['why']}" if PLAIN.fullmatch(row["why"]) else ": the reason is not shown here"


def show(found: dict, problems: list[str]) -> None:
    """Every result, and no text that came from a command."""
    told = []
    for res in found["checks"]:
        print(f"{res['result']} {res['name']}{why(res)}")
        told.append(f"{res['name']} failed on the PR head")
    for row in found["proofs"]:
        name = ci_proofs.name(row)
        left = " (not in the PR, so the Verifier replays it)" if row["result"] == ci_proofs.LEFT_OUT.upper() else ""
        print(f"{row['result']} {name} [{row['method']}]{why(row)}{left}")
        told.append(f"{name}: the Proof does not hold")
    if found["test_count"]:
        print(f"TESTS {found['test_count']['head']} on the PR head, {found['test_count']['base']} on the base")
    for n, row in enumerate(found["extra"], 1):
        print(f"{row['result']} [done] extra {n}: exit {row['exit']}")
    told.append("[done] extra ")
    for row in found["gates"]:
        print(f"{row['result']} {row['gate']}{why(row)}")
        told.append(f"{row['gate']}: ")
    for problem in problems:
        if not problem.startswith(tuple(told)):  # the test count, a missing row, two items on one command
            before, said, _ = problem.partition(recheck.NOT_ON_BASE)
            print(f"     - {before}{said}")


def cmd_ci(_a) -> int:
    path = os.environ.get("GITHUB_EVENT_PATH", "")
    try:
        event = json.loads(Path(path).read_text())
        pr, default = event["pull_request"], event["repository"]["default_branch"]
        head, branch, target, body = pr["head"]["sha"], pr["head"]["ref"], pr["base"]["ref"], pr["body"] or ""
    except (OSError, ValueError, KeyError, TypeError):
        raise core.Usage("`harness ci` runs in GitHub Actions, on a pull_request event. On your machine use `harness verify`")
    main = core.main_root()
    trusted = verifier.committed_config(main, REMOTE, default, lambda name: tip(main, name))
    if not trusted:
        raise core.Fail(f"nothing was checked: {default} has no {core.CONFIG_PATH}. A Team repo keeps it out of git, so only "
                        "`harness verify` on the owner's machine can check this PR. Remove this workflow")
    config, base, base_sha = trusted.config, trusted.base, trusted.base_sha
    key = run_key(branch, config["repo"]["branch_prefix"])
    if not key:
        raise core.Fail("nothing was checked: this is not a harness run's branch")
    if target != base:
        refused = (hotfix.target_problem(config, target, trusted.where) if branch.startswith("hotfix/")
                   else f"the PR targets {target}, not {base}")
        if refused:
            raise core.Fail(f"nothing was checked: {refused}")
    if core.git_run(main, "cat-file", "-e", f"{head}^{{commit}}").returncode:
        raise core.Fail("nothing was checked: the PR head is not on a branch of this repo")
    listed = ci_proofs.read(body)
    if listed is None:
        raise core.Fail(f"nothing was checked: the PR lists no Proofs. Run `harness pr {key}` again")
    claims, settled = ci_proofs.claims(listed)
    fork = core.git(main, "merge-base", head, base_sha if target == base else tip(main, target))
    print(f"VERIFY {key} at {head[:12]} · checks from {trusted.where} at {base_sha[:12]}")
    with tempfile.TemporaryDirectory(dir=os.environ.get("RUNNER_TEMP") or None) as store:
        (Path(store) / "logs").mkdir()
        c = verifier.Candidate(core.Run(key), config, Path(store))
        try:
            with contextlib.redirect_stdout(io.StringIO()):  # an adapter may print what a server said
                found, problems = verifier.check_head(None, c, head, base_sha, fork, ci_proofs.strip(body), claims,
                                                      settled)
        except Exception as e:  # its text may quote a command or what it printed
            raise core.Fail(f"the checks could not run ({type(e).__name__}). `harness verify {key}` on the owner's machine "
                            "says why")
    show(found, problems)
    if problems:
        print(f"NOT VERIFIED {key} {head[:12]}. The output of a failed command is not shown here, because it could hold a "
              f"secret: run it yourself, or `harness verify {key}`")
        return 1
    print(f"CI PASSED {key} {head[:12]}. The Verifier still has the reviews to do")
    print(ci_pass.line({
        "harness": json.loads((core.PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text())["version"],
        "head": head, "base": target, "fork": fork,
        "config": ci_pass.config_digest(main, base_sha),
        "checks": [[res["name"], res["result"], res.get("tests_ran")] for res in found["checks"]],
        "tests": found["test_count"], "extra": [row["result"] for row in found["extra"]],
        "gates": [[row["gate"], row["result"]] for row in found["gates"]],
        "proofs": {ci_proofs.name(row): ci_proofs.digest(row) for row in listed if any(
            done["result"] == replay.PASS and ci_proofs.name(done) == ci_proofs.name(row) for done in found["proofs"])}}))
    return 0


def register(sub) -> None:
    s = sub.add_parser("ci", help="in GitHub Actions: run the checks on the PR head and replay the Proofs the PR lists")
    s.set_defaults(fn=cmd_ci)
