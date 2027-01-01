"""The Verifier: a process the run did not start, which decides whether the run is delivered (ADR 0007).

A run's `done` is a claim. `harness verify <T>` reads that claim from the run folder and nothing else. The
tree is the PR head, in a fresh worktree. The check commands come from the config committed on the base, or from
the copy the owner approved when the base has none (`approval.py`).
The Proofs are the run's commands, run again here (`replay.py`). The reviewers are started here, whatever the
run's own reviews say (`verifier_reviews.py`).
What it finds is a Verification, stored where Autopilot looks for it (`verification.py`).
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import re
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import approval
import ci_pass
import ci_proofs
import core
import docs_pass
import hotfix
import owner_fix
import owner_token
import recheck
import replay
import review_rounds
import session
import stale_base
import suite_count
import verification
import verifier_reviews

CHECKS = ("typecheck", "lint", "test")
PR_FIELDS = "url,state,headRefOid,headRefName,baseRefName,body"


class Candidate(core.Run):
    """The PR head as something the adapter can run commands on. It holds none of the run's own files."""

    def __init__(self, claimed: core.Run, config: dict, store: Path):
        self.key, self.main, self.config, self.dir = claimed.key, claimed.main, config, store
        self._state = core.State()
        # The claimed simulator is where the tests run, not evidence. The value goes into a shell command.
        sim = claimed.state().sim_udid
        if re.fullmatch(r"[A-Za-z0-9-]+", sim):
            self._state.update(sim_udid=sim)

    def state(self) -> core.State:
        return core.State(self._state.text)

    def set(self, **values) -> None:
        self._state.update(**values)  # in memory: a server's port, for one replay

    def journal(self, kind: str, text: str) -> None:
        """The run's journal is the run's. What the Verifier does goes into the Verification."""

    def at(self, root: Path) -> None:
        self._state.update(worktree=str(root))


# ---------------------------------------------------------------- what is trusted: the base and the PR

class Trusted(NamedTuple):
    """The config the Verifier checks with, and where it came from."""
    config: dict
    base: str
    base_sha: str
    where: str
    differs: list[str] = []  # how the main checkout's config differs from an approved copy that was used


def committed_config(main: Path, remote: str, start: str, tip) -> Trusted | None:
    """The config committed on `start`, or on the branch it names as the base. None when `start` has none."""
    config, where, branch, seen = None, "", start, set()
    while branch not in seen:  # a config may name another branch as the base: that one's config decides
        seen.add(branch)
        text = core.git_run(main, "show", f"{tip(branch)}:{core.CONFIG_PATH}")
        if text.returncode:
            break
        where = f"{remote}/{branch}"
        config = core.parse_config(text.stdout, f"{core.CONFIG_PATH} on {where}")
        branch = config["repo"]["base"]
    return Trusted(config, branch, tip(branch), where) if config else None


def base_config(main: Path, local: dict) -> Trusted:
    """The config committed on the base, or the copy the owner approved when the base has none (a Team repo).

    The main checkout's own config is a file the run can edit. All it gives here is the remote's name, and only
    while nothing is approved. A branch that only it calls the base is not looked at: a run can push one.
    """
    approved = approval.approved(main)
    repo = (approved or local)["repo"]
    remote = repo["remote"]
    default = core.default_branch(main, remote)
    if not default and not approved:
        raise core.Usage(f"cannot read the default branch of {remote}")
    for branch in dict.fromkeys(filter(None, (default, repo["base"] if approved else ""))):
        # `tip` raises for a branch that cannot be fetched: that is not one without a config.
        found = committed_config(main, remote, branch, lambda name: tip(main, remote, name))
        if found:
            return found
    if not approved:
        raise core.Fail(f"{remote}/{default} has no {core.CONFIG_PATH}, and {approval.missing(main)}. Read the "
                        f"main checkout's, run `{approval.COMMAND}` from your own terminal, then verify again")
    return Trusted(approved, repo["base"], tip(main, remote, repo["base"]),
                   f"{approval.WHERE} (the base has none committed)", approval.differs(main))


def tip(main: Path, remote: str, branch: str) -> str:
    sha = core.fetch(main, remote, branch)
    if not sha:
        raise core.Usage(f"cannot fetch {remote}/{branch}")
    return sha


def view_pr(claimed: core.Run) -> dict:
    url = claimed.state().pr
    if not url:
        raise core.Fail(f"{claimed.key} has no PR to verify")
    p = core.gh("pr", "view", url, "--json", PR_FIELDS, cwd=claimed.main)
    if p.returncode != 0:
        raise core.Usage(f"gh pr view failed: {p.stderr.strip()}")
    return json.loads(p.stdout)


def pr_problems(key: str, pr: dict, trusted: Trusted) -> list[str]:
    """Why the PR the run names is not this ticket's PR onto the base, or a Hotfix's onto a release branch."""
    own, target = trusted.config["repo"]["branch_prefix"] + key.lower(), pr["baseRefName"]
    out = []
    if pr["headRefName"] not in (own, f"hotfix/{key}"):
        out.append(f"the PR's branch is {pr['headRefName']}, not {own}: it is not this ticket's PR")
    elif target != trusted.base and pr["headRefName"] == own:
        out.append(f"the PR targets {target}, not {trusted.base}")
    elif target != trusted.base:
        out += filter(None, [hotfix.target_problem(trusted.config, target, trusted.where)])
    if pr["state"] == "CLOSED":
        out.append("the PR is closed")
    return out


# ---------------------------------------------------------------- the checks

def settle_check(c: Candidate, name: str, ran: dict, base: dict, log: Path) -> dict:
    """What the Verification keeps about one check. A failure that is the same on the base is known-red."""
    raw, scrub = c.config["commands"][name].strip().replace("{files}", ""), core.adapter_redact(core.adapter(c), c)
    res = {"name": name, "cmd": scrub(raw) if scrub else raw, "result": "FAIL", "why": ran.get("why", ""),
           "log": str(log) if "exit" in ran else "", **{k: ran[k] for k in ("exit", "tests_ran", "did_not_run") if k in ran}}
    if ran.get("exit") == 0:
        return {**res, "result": "PASS"}
    if res["why"]:  # it could not run, or 0 tests ran: nothing to compare
        return res
    if base.get("raw_exit") and ran["signature"] == base["signature"]:
        return {**res, "result": "KNOWN-RED"}
    return {**res, "why": f"exit {ran['raw_exit']}"}


def overstated(r: core.Run, c: Candidate, found: dict, head: str) -> list[dict]:
    """What the run called passed, and is false on the PR head: `kind`, `what` and `why` of each.

    Only results count. A finding of a reviewer, the wording of the PR, a contract the owner has not approved, and
    what could not run here are reasons to send a claim back, and not a false result. Neither is a failure on a head
    somebody else pushed: the run has claimed nothing about that one. `done` passes only with every check and gate, so
    the claim itself says they passed. The run's own files are not asked: one that is missing would hide it.
    """
    if r.root.exists() and r.head() != head:
        return []
    ad, out = core.adapter(c), []

    def false(kind: str, what: str, why: str) -> None:
        out.append({"kind": kind, "what": what, "why": " ".join(why.split())})

    for res in found.get("checks", []):
        # Without `exit` it was never started. The log of one that ran may say the machine failed.
        if res["result"] == "FAIL" and "exit" in res and "did_not_run" not in res and not replay.environment(
                ad, {"typecheck": "build", "lint": "lint"}.get(res["name"], "test"), Path(res["log"]).read_text(), c):
            false("check", res["name"], res["why"])
    for row in found.get("proofs", []):
        if row.get("refuted"):
            false("proof", row["item"] + (" companion" if row.get("companion") else ""), row["why"])
    count = found.get("test_count") or {}
    if None not in (count.get("head"), count.get("base")):
        # A drop the run did declare is no secret: it waits for the owner's approval.
        texts = ["", recheck.claimed_contract(r), *recheck.contracts(r.main, r.key, found["base_sha"])]
        drops = [suite_count.drop_problem(count["head"], count["base"], suite_count.declared(text)[0]) for text in texts]
        if all(drops):
            false("tests", "test count", drops[0])
    for row in found.get("extra", []):
        if row["result"] == "FAIL":
            false("extra", row["cmd"], f"exit {row['exit']}")
    for row in found.get("reproductions", []):
        if row.get("refuted"):
            false("reproduction", f"fix {row['fix']}", row["why"])
    for row in found.get("gates", []):
        if row.get("refuted"):
            false("gate", row["gate"], row["why"])
    return out


def check_head(claimed: core.Run | None, c: Candidate, head: str, base_sha: str, fork: str, body: str,
               claims: replay.Claims, settled: dict[str, dict] | None = None) -> tuple[dict, list[str]]:
    """Decide everything that needs no model, on fresh worktrees of the PR head and of `fork`, where it left the
    branch it targets. The contract on the base counts, also for a Hotfix: `base_sha` is that base's newest commit.

    CI calls it with no run folder (`claimed` None) and with the Proofs the PR lists (`ci.py`); `settled` are those
    with nothing to replay there. Returns (the Verification's `checks`, `proofs`, `test_count`, `extra` and `gates`, problems).
    """
    found = {"checks": [], "proofs": [], "test_count": {}, "extra": [], "gates": []}
    names = [name for name in CHECKS if (c.config["commands"].get(name) or "").strip()]
    if not names:
        return found, ["no check commands are configured on the base"]
    ad = core.adapter(c)
    c.set(base_sha=fork)  # what an adapter hook measures the change from
    ev = recheck.Evidence(c.key, head, fork, body, recheck.contracts(c.main, c.key, base_sha),
                          recheck.claimed_contract(claimed) if claimed else "")
    logs = {name: c.dir / "logs" / f"{name}.log" for name in names}
    with core.worktree_at(c, head, "verify") as root:
        if core.git(root, "rev-parse", "HEAD") != head:
            raise core.Usage(f"the worktree {root} is not at the PR head {head[:12]}")
        c.at(root)
        with replay.Servers(c, ad) as servers:
            ran = {name: recheck.run(c, ad, name, root, servers, logs[name]) for name in names}
            recheck.look(c, ad, ev, "head", servers)
        found["proofs"], unproven = replay.replay_all(claims, c, root, settled)
        found["extra"], broken = recheck.extra(c, ad, root)
    again = [name for name in names if ran[name].get("exit") and not ran[name].get("why")]
    if recheck.countable(c.config):
        again.append("test")
    base = {}
    if again or any(gate.look for gate in ad.gates):
        with core.worktree_at(c, fork, "verify-base") as root:
            c.at(root)
            with replay.Servers(c, ad, "the base") as servers:
                base = recheck.base_checks(c, ad, again, root, servers)
                recheck.look(c, ad, ev, "base", servers)
    found["checks"] = [settle_check(c, name, ran[name], base.get(name, {}), logs[name]) for name in names]
    failed = [f"{res['name']} failed on the PR head: {res['why']}" for res in found["checks"] if res["result"] == "FAIL"]
    found["test_count"], fewer = recheck.count(c.config, ev, ran.get("test", {}), base.get("test", {}))
    found["gates"], refused = recheck.adapter_gates(claimed, c, ad, ev)
    return found, failed + fewer + unproven + broken + refused


def finish_head(claimed: core.Run, c: Candidate, head: str, base_sha: str, fork: str, body: str, claims: replay.Claims,
                passed: ci_pass.Pass) -> tuple[dict, list[str]]:
    """The same answer as `check_head`, when a CI run has decided most of it: only what CI could not do is done here."""
    ad = core.adapter(c)
    c.set(base_sha=fork)
    ev = recheck.Evidence(c.key, head, fork, body, recheck.contracts(c.main, c.key, base_sha),
                          recheck.claimed_contract(claimed))
    done = passed.proofs(claimed, c, claims)
    left = [row for (item, companion), row in claims.rows.items() if replay.row_name(item, companion) not in done]
    with core.worktree_at(c, head, "verify", prepare=any(row.get("replay") for row in left)) as root:
        rows, unproven = replay.replay_all(claims, c, root, done)
    gates, refused = recheck.adapter_gates(claimed, c, ad, ev, again=False)
    return {**passed.found(c.config), "proofs": rows, "gates": passed.gates() + gates}, unproven + refused


def docs_problems(main: Path, config: dict, head: str, fork: str, body: str) -> list[str]:
    """The docs pass on the PR's own diff."""
    if docs_pass.watch(config) == {}:
        return []
    return docs_pass.problems(config, main, head, stale_base.changed(main, fork, head), body)


# ---------------------------------------------------------------- the command

@contextlib.contextmanager
def only_one(store: Path, key: str):
    """Two Verifiers of one ticket would share a worktree. `harness ci-fix` holds this too: a run that took its claim
    back while a Verifier works on it would make a failed Verification not count."""
    store.mkdir(parents=True, exist_ok=True, mode=0o700)
    (store / "logs").mkdir(exist_ok=True)
    with (store / ".lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise core.Fail(f"a Verifier or `harness ci-fix` is at work on {key} right now")
        yield


AT_WORK = "verifying"


@contextlib.contextmanager
def noted(store: Path):
    """Say that a Verifier works on this ticket. `only_one`'s lock is no sign of it: to try that lock could make a
    Verifier that starts just then fail, and `harness ci-fix` holds it too."""
    note = store / AT_WORK
    session.note_process(note)
    try:
        yield
    finally:
        note.unlink(missing_ok=True)


def at_work(main: Path, key: str) -> str:
    """Since when a Verifier works on this ticket, whoever started it. '' when none does."""
    try:
        note = verification.folder(main, key) / AT_WORK
        since = datetime.fromtimestamp(note.stat().st_mtime).astimezone().isoformat(timespec="seconds")
        return since if session.noted_process(note) else ""
    except (OSError, ValueError):
        return ""


def claimed_checks(r: core.Run) -> str:
    """What the run says its own checks did. It is compared with the Verification, and never believed."""
    try:
        return "pass" if json.loads((r.dir / "verify" / "checks.json").read_text())["ok"] else "fail"
    except (OSError, ValueError, KeyError, TypeError):
        return "none"


REPORT = "verification.json"


def report(r: core.Run, record: dict, path: Path) -> None:
    """A copy of what failed, for the run to read, gone after a pass. The Verification stays where no run writes."""
    target, rows = r.dir / "reports" / REPORT, record["reviews"]
    if not record["problems"]:
        return target.unlink(missing_ok=True)
    out = {"head": record["head"], "at": record["at"], "problems": record["problems"], "verification": str(path),
           "findings": [{**f, "review": row["kind"]} for row in rows for f in row["findings"] if f["status"] == "open"]}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, indent=2))


def send_back(r: core.Run, head: str, problems: list[str], counts: bool = True) -> None:
    """The claim failed: the run is running again, and the failure counts as a Review round.

    At round 3 the run waits on the owner instead of going on, as it does when its own round 3 ends open.
    `counts` is False for a Stale base: somebody else moved it, so it costs the run no round.
    """
    state = r.state()
    if not counts:
        return r.set(status="work", claimed="", delivered="", review_returned=head, review_returned_at=core.now())
    number = state.review_returns + 1
    r.set(status="work", claimed="", delivered="", review_returns=number, review_returned=head,
          review_returned_at=core.now())
    try:
        kinds = review_rounds.required(state, security=bool(review_rounds.security_triggers(r)))
    except core.Fail:  # no Lane: nothing the run reviewed counts
        kinds = []
    own = review_rounds.round_count(review_rounds.counted(core.load_reviews(r), state), kinds)
    if own + number >= review_rounds.CAP:
        review_rounds.open_cap(r, own + number, head, f"ended with a failed Verification: {'; '.join(problems)}",
                               by="verifier")


FINDING = r"V\d+-F\d+"
ABOUT = re.compile(rf"(?:the )?(?:verifier\b|(?:findings? )?{FINDING}\b)|{re.escape(stale_base.WAIT)}", re.IGNORECASE)
NAMED = re.compile(rf"\W*(?:(?:and|the|verifier(?:'s)?|findings?)\W+)*({FINDING})\b", re.IGNORECASE)


def asks_about_it(state: core.State) -> bool:
    """Whether the run's owner wait is about the Verification, so that a pass answers it.

    How the reason starts says so: with a finding of the Verifier's or its name, as `references/after-pr.md` tells the
    run to write it, or as `harness sync` writes a Stale base. Any other wait may only mention one, and stays the owner's.
    """
    return state.waiting == "owner" and bool(ABOUT.match(state.waiting_reason))


def asked_findings(state: core.State) -> list[str]:
    """The findings the wait's reason starts with: `V1-F1 and V2-F3 are wrong: …` names two."""
    out, at = [], 0
    while asks_about_it(state) and (found := NAMED.match(state.waiting_reason, at)):
        out.append(found[1].upper())
        at = found.end()
    return out


def end_wait(r: core.Run, by: str, finding: str = "") -> None:
    """End the owner wait that was about the Verification. With `finding`, only one about that finding and no other
    that is still open."""
    left = verifier_reviews.open_ids(r.main, r.key) if finding else set()
    with r.hold():
        state = r.state()
        named = asked_findings(state)
        if not asks_about_it(state) or finding and (finding not in named or left & set(named)):
            return
        r.set(**core.wait_ended(state))
        core.ask_next(r)
    r.journal("resumed", f"{by} ended the wait on the owner: {state.waiting_reason}")
    print(f"WAIT ENDED {r.key} {state.waiting_reason}")


def settle(r: core.Run, started: str, record: dict, returned: bool, note: str, counts: bool = True) -> bool:
    """Copy the result into the run's state, for its scorecard and cleanup. No gate reads it from there.

    True when the claim went back to the run just now.
    """
    if r.state().status != started:
        return False  # the owner reopened the run while the Verifier worked
    passed = record["result"] == verification.PASS
    r.journal("shipped" if passed else "found", " ".join(note.split()))
    if passed:
        with r.hold():
            if r.state().review_cap_by:
                review_rounds.lift_cap(r)
        r.set(status="delivered", delivered=core.now(), review_returned="", review_returned_at="")
        if started == "work":
            r.set(claimed=core.now())
        end_wait(r, f"the Verification of {record['head'][:12]} passed and")
    elif started == "work":
        returned = False  # the owner ran it again by hand: the run has this claim back already
    elif returned:
        send_back(r, record["head"], record["problems"], counts)
    else:
        r.set(status=core.CLAIMED, delivered="")
    import learn
    learn.write_scorecard(r, r.dir)
    return returned


def print_reviews(rows: list[dict]) -> None:
    for row in rows:
        ids = [f["id"] for f in review_rounds.open_blocking([row])]
        what = row["why"] or (f"open: {', '.join(ids)}" if ids else "no P1/P2 open")
        again = " (this head was already reviewed)" if row.get("reused") else ""
        print(f"{'ERROR' if row['result'] == verifier_reviews.ERROR else 'FAIL' if ids else 'PASS'} "
              f"{row['kind']} review {row['from'][:12]}..: {what}{again}"
              + (f"  → {row['folder']}" if row["result"] == verifier_reviews.ERROR else ""))
        for f in row["findings"]:
            if f["status"] == "open" and f["id"] not in ids:
                print(f"     - {f['id']} {f['severity']} {f['origin']}, does not block: "
                      f"{f.get('file') or '-'}:{f.get('line') or 0} {f['summary']}")


def print_gates(record: dict) -> None:
    counted = record["test_count"]
    if counted:
        print(f"TESTS {counted['head'] if counted['head'] is not None else '?'} on the PR head, "
              f"{counted['base'] if counted['base'] is not None else '?'} on the base")
    for row in record["extra"]:
        print(f"{row['result']} [done] extra `{row['cmd']}`" + (f"  → tail -50 {row['log']}" if row["exit"] else ""))
    for row in record["gates"]:
        print(f"{row['result']} {row['gate']}" + (f": {row['why']}" if row["why"] else ""))


def cmd_approve_contract(a) -> int:
    """The owner's yes to a contract, kept where the Verifier reads it. A run edits every other copy (ADR 0007)."""
    r = core.Run(a.key.upper() if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*-[0-9]+", a.key) else a.key)
    if not re.fullmatch(r"[A-Za-z0-9-]+", r.key):
        raise core.Usage(f"not a run key: {r.key}")
    inside = session.inside_run(r)
    if inside:
        raise core.Fail(f"the run cannot approve its own contract: {inside}. Run `harness approve-contract {r.key}` "
                        "from your own terminal")
    path = Path(a.file or r.state().contract or r.main / "tickets" / f"{r.key}.md").expanduser()
    try:
        text = path.read_text()
    except (OSError, ValueError) as e:
        raise core.Usage(f"cannot read the contract {path}: {e}")
    if not text.strip():
        raise core.Usage(f"the contract {path} is empty")
    before = verification.approved_contract(r.main, r.key)
    if text == before:
        print(f"APPROVED already: {path} is the copy the Verifier uses for {r.key}")
        return 0
    print("\n".join(approval.changes(before, text, str(path))))
    stored = verification.approve_contract(r.main, r.key, text, "owner")
    print(f"APPROVED the contract of {r.key} as it is above → {stored}")
    return 0


def cmd_verify(a) -> int:
    r = core.Run(a.key).require()
    inside = session.inside_run(r)
    if inside:
        raise core.Fail(f"the run cannot verify itself: {inside}. Run `harness verify {r.key}` from your own terminal, "
                        f"or leave it to Autopilot")
    if a.note and not a.dismiss:
        raise core.Usage("--note goes with --dismiss")
    store = verification.folder(r.main, r.key)
    with only_one(store, r.key), noted(store):
        if a.dismiss:
            given = {"finding": a.dismiss, "words": a.note}
            with owner_token.use(r, owner_token.DISMISS, given) as said:
                found = verifier_reviews.dismiss(r.main, r.key, a.dismiss, said["words"])
            r.journal("decided", f"owner dismissed {a.dismiss}: {said['words']}")
            print(f"DISMISSED {a.dismiss} {found['severity']} {found['summary']}")
        try:
            return check_claim(r, store, bool(a.dismiss))
        finally:  # not before: Autopilot tells a run whose wait is over to go on, and this checks its claim
            if a.dismiss:
                end_wait(r, f"the owner's dismissal of {a.dismiss}", a.dismiss)


def decide_head(r: core.Run, c: Candidate, pr: dict, base: str, base_sha: str, fork: str,
                body: str) -> tuple[dict, list[str], dict]:
    """The checks and the replay, from a CI run whose pass counts, or done here. The last part says which it was."""
    head, problems = pr["headRefOid"], []
    try:
        claims = replay.read_claims(r)
    except core.Fail as e:
        claims, problems = replay.Claims([], {}), [str(e)]
    passed, why = ci_pass.find(c.main, c.config, pr, base, base_sha)
    if passed:
        print(f"CI passed on {head[:12]}, so its checks and replay count: {passed.url}")
        found, wrong = finish_head(r, c, head, base_sha, fork, body, claims, passed)
        return found, problems + wrong, {"url": passed.url, "harness": passed.record["harness"]}
    if why:
        print(f"CI does not count: {why}. The checks and the replay run here")
    found, wrong = check_head(r, c, head, base_sha, fork, body, claims)
    return found, problems + wrong, {"why": why} if why else {}


def check_claim(r: core.Run, store: Path, dismissed: bool) -> int:
    status, returned = r.state().status, r.state().review_returned
    # A claim the Verifier sent back can be checked again by hand, while the PR is still at that head.
    if status not in core.FINISHED_STATUSES and not (status == "work" and returned):
        if dismissed:
            print(f"{r.key} has not claimed done: its next claim is checked with this answer")
            return 0
        raise core.Fail(f"{r.key} has not claimed done (status {status or '-'}): there is no claim to verify")
    trusted = base_config(r.main, r.config)
    config, base, base_sha, source, differs = trusted
    pr = view_pr(r)
    head = pr["headRefOid"]
    if status == "work" and head != returned:
        if dismissed:
            print(f"The PR has moved on from {returned[:12]}: {r.key}'s next claim is checked with this answer")
            return 0
        raise core.Fail(f"{r.key} has not claimed done again since the Verifier sent it back at {returned[:12]}")
    refused, own, errors, found, reviews = pr_problems(r.key, pr, trusted), [], [], {}, []
    false_claims: list[dict] = []
    body, ci = ci_proofs.strip(pr.get("body") or ""), {}
    print(f"VERIFY {r.key} {pr['url']} at {head[:12]} · checks from {source}")
    if differs:
        print(f"DIFFERS the main checkout's {core.CONFIG_PATH} is not that copy, and is not used. If the change is yours, "
              f"run `{approval.COMMAND}`:\n" + "\n".join(f"     {line}" for line in differs))
    if not refused:
        remote = config["repo"]["remote"]
        pushed = core.fetch(r.main, remote, pr["headRefName"])
        if pr["state"] == "OPEN" and pushed != head:  # a PR in another repo, or a push a moment ago
            refused = [f"the PR head is not {remote}/{pr['headRefName']} ({pushed[:12] or 'missing'})"]
    moved, target, target_sha, fork = None, base, base_sha, ""
    if not refused:
        if core.git_run(r.main, "cat-file", "-e", f"{head}^{{commit}}").returncode:
            raise core.Usage(f"cannot fetch the PR head {head[:12]}")
        moved = stale_base.of_pr(r.main, r.key, pr, base, base_sha, f"{config['repo']['remote']}/{base}")
        if pr["baseRefName"] != base:  # a Hotfix: its release branch holds commits that are not the run's
            target, target_sha = pr["baseRefName"], tip(r.main, config["repo"]["remote"], pr["baseRefName"])
        fork = core.git(r.main, "merge-base", head, target_sha)
        if target != base:
            print(f"MEASURED from {target} at {fork[:12]}, the branch this Hotfix targets")
    stale = bool(moved and moved.stale)
    if stale:  # the code has to change anyway, so no check, Proof or reviewer is spent on it
        own = stale_base.problems(moved)
        # This record replaces the one of the same head. What was found there still stands.
        before = verification.load(r.main, r.key, head) or {}
        reviews, false_claims = before.get("reviews") or [], before.get("overstated") or []
    elif not refused:
        if moved and moved.commits:
            print(f"BASE moved {stale_base.count(moved.commits)} since the run left it, no overlap")
        c = Candidate(r, config, store)
        found, own, ci = decide_head(r, c, pr, base, base_sha, fork, body)
        found["reproductions"], unseen = owner_fix.verify(r, c, pr["url"], head)
        own += unseen
        false_claims = overstated(r, c, {**found, "base_sha": base_sha}, head)
        own += docs_problems(r.main, config, head, fork, body)  # also when a CI pass counts: CI does not ask it
        own += replay.body_problems(body, found["proofs"])
        own += owner_fix.body_problems(body, {row["fix"]: row["result"] for row in found["reproductions"]
                                              if row["result"] in owner_fix.SAY})
        reviews, filed, errors = verifier_reviews.review_head(r, c, head, base_sha, fork)
        own += filed
    results, proofs, gates = found.get("checks", []), found.get("proofs", []), found.get("gates", [])
    problems, said = refused + own + errors, claimed_checks(r)
    record = {
        "ticket": r.key, "head": head, "pr": pr["url"], "base": target, "base_sha": target_sha, "fork": fork,
        "config": source, "config_differs": differs, "ci": ci,
        "base_moved": {"commits": moved.commits, "overlap": moved.overlap, "conflicts": moved.conflicts} if moved else {},
        "claim": {"status": status, "checks": said}, "overstated": false_claims, "checks": results, "proofs": proofs,
        "reproductions": found.get("reproductions", []),
        "test_count": found.get("test_count", {}), "extra": found.get("extra", []), "gates": gates,
        "run_attested": [row.get("item") or row["gate"] for row in proofs + gates if row["result"] == replay.ATTESTED],
        "reviews": reviews, "spent": verifier_reviews.bill(verification.history(r.main, r.key), head, [] if stale else reviews),
        "problems": problems, "result": verification.FAIL if problems else verification.PASS, "at": core.now()}
    path = verification.save(r.main, record)
    if not problems:
        owner_fix.close(r, record["reproductions"], head)
    for res in results:
        why = f" ({res['why']})" if res["why"] else ""
        print(f"{res['result']} {res['name']}{why}" + (f"  → tail -50 {res['log']}" if res["result"] == "FAIL" else ""))
    for row in proofs:
        why = f": {row['why']}" if row["why"] else ""
        print(f"{row['result']} {row['item']}{' companion' if row.get('companion') else ''} [{row['method']}]{why}"
              + (f"  → tail -50 {row['log']}" if row["result"] == "FAIL" and row["log"] else ""))
    for row in record["reproductions"]:
        print(f"{row['result']} fix {row['fix']} Reproduction{': ' + row['why'] if row['why'] else ''}"
              + (f"  → tail -50 {row['log']}" if row["result"] == "FAIL" and row["log"] else ""))
    print_gates(record)
    if not stale:
        print_reviews(reviews)
    for problem in problems:
        print(f"     - {problem}")
    if stale:
        print("STOPPED at the base: no check, Proof or review ran on a head that has to change")
    for row in [] if stale else false_claims:
        print(f"OVERSTATED {row['kind']} {row['what']}: the run called it passed, and here: {row['why']}")
    report(r, record, path)
    back = settle(r, status, record, bool(own), f"Verification of {head[:12]}: {'; '.join(problems) or 'passed'}",
                  counts=not stale)
    print(f"{'NOT VERIFIED' if problems else 'VERIFIED'} {r.key} {head[:12]} → {path}")
    if back:
        print(f"SENT BACK {r.key} is running again: {r.dir / 'reports' / REPORT} says what to fix")
    if not stale and any(review_rounds.open_blocking([row]) for row in reviews):
        print(f"A finding that is wrong is yours to dismiss: `{owner_token.command(r.key, owner_token.DISMISS)}`, then "
              f"`harness verify {r.key} --dismiss <finding>`")
    return 1 if problems else 0


def register(sub) -> None:
    s = sub.add_parser("verify", help="outside the run: check the PR head and decide whether the run is delivered")
    s.add_argument("key", help="run key: the ticket id, or adhoc-<slug>")
    s.add_argument("--dismiss", metavar="ID", help="your answer to a finding of the Verifier's reviewers: it no longer "
                                                   "blocks. Needs an Owner token. The PR is then checked again")
    s.add_argument("--note", help="why you dismiss it (default: the token's words)")
    s.set_defaults(fn=cmd_verify)
    s = sub.add_parser("approve-contract", help="outside the run: approve the ticket contract the Verifier reads removed "
                                                "tests and breaking changes from")
    s.add_argument("key", help="run key: the ticket id, or adhoc-<slug>. The run need not exist yet")
    s.add_argument("--file", help="the contract (default: the run's own, or tickets/<T>.md in the main checkout)")
    s.set_defaults(fn=cmd_approve_contract)
