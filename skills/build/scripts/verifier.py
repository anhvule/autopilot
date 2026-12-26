"""The Verifier: a process the run did not start, which decides whether the run is delivered (ADR 0007).

A run's `done` is a claim. `harness verify <T>` reads that claim from the run folder and nothing else. The
tree is the PR head, in a fresh worktree. The check commands come from the config committed on the base.
The Proofs are the run's commands, run again here (`replay.py`).
What it finds is a Verification, stored where Autopilot looks for it (`verification.py`).
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import re
from pathlib import Path

import core
import known_red
import replay
import session
import verification

CHECKS = ("typecheck", "lint", "test")
# A run starts these for its own tree. The Verifier has none of its own yet, and the run's would answer for the run.
RUN_SERVERS = ("{port}", "{inspector}", "{mock_port}")
PR_FIELDS = "url,state,headRefOid,headRefName,baseRefName,body"


class Candidate(core.Run):
    """The PR head as something the adapter can run commands on. It holds none of the run's own files."""

    def __init__(self, claimed: core.Run, config: dict, store: Path):
        self.key, self.main, self.config, self.dir = claimed.key, claimed.main, config, store
        self._state: dict = {}
        # The claimed simulator is where the tests run, not evidence. The value goes into a shell command.
        sim = claimed.state().get("sim_udid", "")
        if re.fullmatch(r"[A-Za-z0-9-]+", sim):
            self._state["sim_udid"] = sim

    def state(self) -> dict:
        return dict(self._state)

    def set(self, **values) -> None:
        self._state.update({k: str(v) for k, v in values.items()})  # in memory: a server's port, for one replay

    def journal(self, kind: str, text: str) -> None:
        """The run's journal is the run's. What the Verifier does goes into the Verification."""

    def at(self, root: Path) -> None:
        self._state["worktree"] = str(root)


# ---------------------------------------------------------------- what is trusted: the base and the PR

def fetch(main: Path, remote: str, branch: str) -> str:
    """The remote branch's commit, freshly fetched. '' when the remote does not have it."""
    ref = f"refs/remotes/{remote}/{branch}"
    if core.git_run(main, "fetch", "--quiet", "--no-tags", remote, f"+refs/heads/{branch}:{ref}").returncode:
        return ""
    return core.git(main, "rev-parse", ref)


def base_config(main: Path, local: dict) -> tuple[dict, str, str, str]:
    """(config, base branch, base commit, where the config was read).

    It starts at the remote's default branch, because the main checkout's own config is a file the run can
    edit. A Team repo commits no config: then that file is all there is, and the record says so.
    """
    remote = local["repo"]["remote"]
    listed = core.git_run(main, "ls-remote", "--symref", remote, "HEAD").stdout
    default = re.search(r"(?m)^ref: refs/heads/(\S+)\s+HEAD$", listed)
    for branch in dict.fromkeys(filter(None, (default.group(1) if default else "", local["repo"]["base"]))):
        config, where, seen = None, "", set()
        while branch not in seen:  # a config may name another branch as the base: that one's config decides
            seen.add(branch)
            sha = fetch(main, remote, branch)
            text = core.git_run(main, "show", f"{sha}:{core.CONFIG_PATH}") if sha else None
            if text is None or text.returncode:
                break
            where = f"{remote}/{branch}"
            config = core.parse_config(text.stdout, f"{core.CONFIG_PATH} on {where}")
            branch = config["repo"]["base"]
        if config:
            return config, branch, tip(main, remote, branch), where
    if not (main / core.CONFIG_PATH).exists():
        raise core.Usage(f"no {core.CONFIG_PATH} on the base or in the main checkout: nothing says what to check")
    branch = local["repo"]["base"]
    return local, branch, tip(main, remote, branch), "the main checkout (the base has none committed)"


def tip(main: Path, remote: str, branch: str) -> str:
    sha = fetch(main, remote, branch)
    if not sha:
        raise core.Usage(f"cannot fetch {remote}/{branch}")
    return sha


def view_pr(claimed: core.Run) -> dict:
    url = claimed.state().get("pr", "")
    if not url:
        raise core.Fail(f"{claimed.key} has no PR to verify")
    p = core.gh("pr", "view", url, "--json", PR_FIELDS, cwd=claimed.main)
    if p.returncode != 0:
        raise core.Usage(f"gh pr view failed: {p.stderr.strip()}")
    return json.loads(p.stdout)


def pr_problems(key: str, pr: dict, config: dict, base: str) -> list[str]:
    """Why the PR the run names is not this ticket's PR onto the base."""
    own, hotfix = config["repo"]["branch_prefix"] + key.lower(), f"hotfix/{key}"
    out = []
    if pr["headRefName"] not in (own, hotfix):
        out.append(f"the PR's branch is {pr['headRefName']}, not {own}: it is not this ticket's PR")
    elif pr["headRefName"] == own and pr["baseRefName"] != base:
        out.append(f"the PR targets {pr['baseRefName']}, not {base}")
    if pr["state"] == "CLOSED":
        out.append("the PR is closed")
    return out


# ---------------------------------------------------------------- the checks

def run_check(c: Candidate, name: str, root: Path, base_sha: str) -> dict:
    """One check command on the PR head. A failure that is the same on the base is known-red."""
    raw, ad = c.config["commands"][name].strip().replace("{files}", ""), core.adapter(c)
    res = {"name": name, "cmd": raw, "result": "FAIL", "why": "", "log": ""}
    needs = [slot for slot in RUN_SERVERS if slot in raw]
    if needs:
        return {**res, "why": f"it needs {', '.join(needs)}, and the Verifier starts no server"}
    c.at(root)
    scrub, find = core.adapter_redact(ad, c), known_red.test_namer(ad)
    log = c.dir / "logs" / f"{name}.log"
    regex = c.config["commands"].get("tests_ran_regex", "") if name == "test" else ""
    ran = core.run_command(core.expand(raw, c), root, log, regex, ad.count_tests, redact=scrub)
    res.update(cmd=scrub(raw) if scrub else raw, log=str(log), exit=ran["exit"], why=ran.get("why", ""))
    if "tests_ran" in ran:
        res["tests_ran"] = ran["tests_ran"]
    if ran["exit"] == 0:
        return {**res, "result": "PASS"}
    if res["why"]:  # 0 tests ran: nothing to compare
        return res
    with core.worktree_at(c, base_sha, "verify-base") as base_root:
        c.at(base_root)
        base_log = log.with_name(f"{name}-base.log")
        base = core.run_command(core.expand(raw, c), base_root, base_log, redact=scrub)
        same = known_red.failure_signature(log.read_text(), root, find) == known_red.failure_signature(
            base_log.read_text(), base_root, find)
    if base["exit"] != 0 and same:
        return {**res, "result": "KNOWN-RED"}
    return {**res, "why": f"exit {ran['raw_exit']}"}


def check_head(claimed: core.Run, c: Candidate, head: str, base_sha: str) -> tuple[list[dict], list[dict], list[str]]:
    """Run the base's check commands and the run's Proofs on a fresh worktree of the PR head.

    Returns (check results, Proof rows, problems).
    """
    names = [name for name in CHECKS if (c.config["commands"].get(name) or "").strip()]
    if not names:
        return [], [], ["no check commands are configured on the base"]
    fork = core.git(c.main, "merge-base", head, base_sha)
    with core.worktree_at(c, head, "verify") as root:
        if core.git(root, "rev-parse", "HEAD") != head:
            raise core.Usage(f"the worktree {root} is not at the PR head {head[:12]}")
        results = [run_check(c, name, root, fork) for name in names]
        proofs, unproven = replay.replay_all(claimed, c, root)
    failed = [f"{res['name']} failed on the PR head: {res['why']}" for res in results if res["result"] == "FAIL"]
    return results, proofs, failed + unproven


# ---------------------------------------------------------------- the command

@contextlib.contextmanager
def only_one(store: Path, key: str):
    """Two Verifiers of one ticket would share a worktree."""
    store.mkdir(parents=True, exist_ok=True, mode=0o700)
    (store / "logs").mkdir(exist_ok=True)
    with (store / ".lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise core.Fail(f"another Verifier is checking {key} right now")
        yield


def claimed_checks(r: core.Run) -> str:
    """What the run says its own checks did. It is compared with the Verification, and never believed."""
    try:
        return "pass" if json.loads((r.dir / "verify" / "checks.json").read_text())["ok"] else "fail"
    except (OSError, ValueError, KeyError, TypeError):
        return "none"


def settle(r: core.Run, passed: bool, note: str) -> None:
    """Copy the result into the run's state, for its scorecard and cleanup. No gate reads it from there."""
    if r.state().get("status") not in core.FINISHED_STATUSES:
        return  # the owner reopened the run while the Verifier worked
    if passed:
        r.set(status="delivered", delivered=core.now())
    else:
        r.set(status=core.CLAIMED, delivered="")
    r.journal("shipped" if passed else "found", note)
    import learn
    learn.write_scorecard(r, r.dir)


def cmd_verify(a) -> int:
    r = core.Run(a.key).require()
    inside = session.inside_run(r)
    if inside:
        raise core.Fail(f"the run cannot verify itself: {inside}. Run `harness verify {r.key}` from your own terminal, "
                        f"or leave it to Autopilot")
    status = r.state().get("status", "")
    if status not in core.FINISHED_STATUSES:
        raise core.Fail(f"{r.key} has not claimed done (status {status or '-'}): there is no claim to verify")
    store = verification.folder(r.main, r.key)
    with only_one(store, r.key):
        config, base, base_sha, source = base_config(r.main, r.config)
        pr = view_pr(r)
        head = pr["headRefOid"]
        problems, results, proofs = pr_problems(r.key, pr, config, base), [], []
        print(f"VERIFY {r.key} {pr['url']} at {head[:12]} · checks from {source}")
        if not problems:
            remote = config["repo"]["remote"]
            pushed = fetch(r.main, remote, pr["headRefName"])
            if pr["state"] == "OPEN" and pushed != head:  # a PR in another repo, or a push a moment ago
                problems = [f"the PR head is not {remote}/{pr['headRefName']} ({pushed[:12] or 'missing'})"]
        if not problems:
            if core.git_run(r.main, "cat-file", "-e", f"{head}^{{commit}}").returncode:
                raise core.Usage(f"cannot fetch the PR head {head[:12]}")
            results, proofs, problems = check_head(r, Candidate(r, config, store), head, base_sha)
            problems += replay.body_problems(pr.get("body") or "", proofs)
        said = claimed_checks(r)
        path = verification.save(r.main, {
            "ticket": r.key, "head": head, "pr": pr["url"], "base": base, "base_sha": base_sha, "config": source,
            "claim": {"status": status, "checks": said}, "checks": results, "proofs": proofs,
            "run_attested": [row["item"] for row in proofs if row["result"] == replay.ATTESTED], "problems": problems,
            "result": verification.FAIL if problems else verification.PASS, "at": core.now()})
    for res in results:
        why = f" ({res['why']})" if res["why"] else ""
        print(f"{res['result']} {res['name']}{why}" + (f"  → tail -50 {res['log']}" if res["result"] == "FAIL" else ""))
    for row in proofs:
        why = f": {row['why']}" if row["why"] else ""
        print(f"{row['result']} {row['item']}{' companion' if row.get('companion') else ''} [{row['method']}]{why}"
              + (f"  → tail -50 {row['log']}" if row["result"] == "FAIL" and row["log"] else ""))
    for problem in problems:
        print(f"     - {problem}")
    if said == "pass" and any(res["result"] == "FAIL" for res in results):
        print("OVERSTATED the run recorded its checks as passed")
    settle(r, not problems, f"Verification of {head[:12]}: {'passed' if not problems else '; '.join(problems)}")
    print(f"{'NOT VERIFIED' if problems else 'VERIFIED'} {r.key} {head[:12]} → {path}")
    return 1 if problems else 0


def register(sub) -> None:
    s = sub.add_parser("verify", help="outside the run: check the PR head and decide whether the run is delivered")
    s.add_argument("key", help="run key: the ticket id, or adhoc-<slug>")
    s.set_defaults(fn=cmd_verify)
