"""The Forward-port: a Hotfix carried onto main by the same run, as a second draft PR. When main may never have had the
code, the owner chooses: there is nothing to port, or it is brought there all the same.

The Reproduction proofs made here live in `verify/forward-port.jsonl`, apart from the run's own proofs,
which belong to the Hotfix's build.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import api_calls
import core
import diagnosis
import hotfix
import probes

CONFLICT = "forward-port conflict"
NOT_THERE = "forward-port: "  # and then that the base has none of the changed files
NOTHING, BRING = CHOICES = ("nothing", "bring")
SAYS_NOTHING = re.compile(r"(?im)^.*\bforward[- ]port\b.*\bnothing to port\b")


def owed(state: core.State) -> bool:
    """A Hotfix that builds owes a Forward-port."""
    return diagnosis.investigates(state) and hotfix.is_hotfix(state)


def settled(state: core.State) -> bool:
    """Whether the owner said that there is nothing to port."""
    return state.forward_port_choice == NOTHING


def waits(state: core.State) -> bool:
    """Whether the run waits on the owner about its Forward-port, to choose or to resolve."""
    return (state.waiting == "owner" and bool(state.forward_port_conflict)
            and state.waiting_reason.startswith((CONFLICT, NOT_THERE)))


def _undecided(state: core.State) -> bool:
    """Nothing is carried yet and the owner has not chosen. Once some of it is on the Forward-port, there was something."""
    return not (state.forward_port_choice or state.forward_port_picked or state.forward_port_pr)


def asks(state: core.State) -> bool:
    """Whether the run waits for the owner's choice. The wait an older version left for a conflict is the same question."""
    return waits(state) and _undecided(state)


def _question(r) -> str:
    return f": nothing to port, or bring it to {r.config['repo']['base']}?"


def choices(r) -> list[dict]:
    """The two choices as the owner is shown them, in the order of CHOICES."""
    base = r.config["repo"]["base"]
    by_hand = "You resolve the conflict by hand, and a" if r.state().waiting_reason.startswith(CONFLICT) else "A"
    return [{"text": "Nothing to port", "means": f"No second pull request. The Hotfix's own says that {base} does not need it."},
            {"text": f"Bring it to {base}", "means": f"{by_hand} second pull request carries the Hotfix to {base}."}]


def choice_problem(state: core.State, choice: str) -> str:
    """Why the owner cannot choose this now, or ''. A choice they made can be changed until something is carried."""
    if not (asks(state) or state.forward_port_choice):
        return "its Forward-port asks nothing"
    if choice == NOTHING and (state.forward_port_picked or state.forward_port_pr):
        return "its Forward-port carries the Hotfix already"
    return ""


def _pick(state: core.State, port: Path) -> str:
    since = state.forward_port_picked or state.must(core.State.base_sha)
    return f"git -C \"{port}\" cherry-pick {since}..{state.forward_port_conflict}"


def _by_hand(state: core.State, port: Path) -> str:
    return f"`{_pick(state, port)}`, resolve and commit"


def happened(r) -> str:
    """What a wait about the Forward-port says happened, without the question or the command that follows it."""
    what = r.state().waiting_reason.removesuffix(_question(r)).split(". By hand: ")[0]
    if what.startswith(CONFLICT):
        return f"The Hotfix conflicts with {r.config['repo']['base']}{what.removeprefix(CONFLICT)}"
    return what.removeprefix(NOT_THERE)


def by_hand(r) -> str:
    """The command that starts the owner's resolution, once they chose to bring it. '' before that."""
    s, port = r.state(), root(r)
    return _pick(s, port) if port and s.waiting_reason.startswith(CONFLICT) and not asks(s) else ""


def root(r) -> Path | None:
    path = r.state().forward_port_worktree
    return Path(path) if path else None


def _head(where: Path) -> str:
    return core.git(where, "rev-parse", "HEAD")


def _dirty(where: Path) -> list[str]:
    return [line for line in core.git(where, "status", "--porcelain").splitlines() if line.strip()]


def _commits(where: Path, span: str) -> int:
    return int(core.git(where, "rev-list", "--count", span))


def current_problems(r) -> list[str]:
    """Whether the Forward-port worktree holds the Hotfix as it is now, committed."""
    s, port = r.state(), root(r)
    if settled(s):
        return ["the owner chose that there is nothing to port, so there is no Forward-port"]
    if not port or not port.exists():
        return [f"no Forward-port: `harness forward-port {r.key}`"]
    if s.forward_port_picked != r.head():
        return [f"the Forward-port does not carry the Hotfix HEAD: `harness forward-port {r.key}`"]
    return [f"Forward-port uncommitted: {line}" for line in _dirty(port)]


def _make_worktree(r) -> Path:
    s, port = r.state(), root(r)
    if port and port.exists():
        return port
    branch = s.forward_port_branch or r.config["repo"]["branch_prefix"] + r.key.lower() + "-forward-port"
    port = r.main / ".worktrees" / f"{r.key}-forward-port"
    core.git(r.main, "worktree", "prune")
    if s.forward_port_branch:  # the folder was removed: the branch still holds the work
        core.git(r.main, "worktree", "add", "--quiet", str(port), branch)
    else:
        remote, base = r.config["repo"]["remote"], r.config["repo"]["base"]
        start = base
        if core.git_run(r.main, "remote", "get-url", remote).returncode == 0:
            core.git(r.main, "fetch", "--quiet", remote, base)
            start = f"{remote}/{base}"
        sha = core.git(r.main, "rev-parse", start)
        core.git(r.main, "worktree", "add", "--quiet", "--no-track", "-b", branch, str(port), sha)
        r.set(forward_port_branch=branch, forward_port_base_sha=sha)
    r.set(forward_port_worktree=str(port))
    for line in core.prepare_worktree(r.main, r.config, port, r.dir / "logs" / "setup-forward-port.log"):
        print(line)
    return port


def _wait(r, port: Path, head: str, what: str) -> int:
    """Wait on the owner: to choose, or to resolve a conflict once it is known that there is something to port."""
    import owner_token  # it reads this module
    with r.hold():
        r.set(forward_port_conflict=head, forward_port_conflict_at=_head(port))
        s = r.state()
        if settled(s):  # chosen while git worked
            return _say_settled(r)
        choose = _undecided(s)
        reason = what + (_question(r) if choose else f". By hand: {_by_hand(s, port)}")
        if (s.waiting, s.waiting_reason) != ("owner", reason):  # the same question keeps its mark
            r.set(waiting="owner", waiting_reason=reason, waiting_since=core.now())
            r.journal("blocked", f"waiting on owner: {reason}")
    print(f"WAITING-OWNER {r.key} {reason}")
    if choose:
        print(f"Nothing was applied. End the turn. The owner chooses through the program that carries their answers, or with "
              f"`{owner_token.command(r.key, owner_token.PORT)}` from their own terminal and then `harness owner {r.key} "
              f"{owner_token.PORT}`. Then run `harness forward-port {r.key}` again.")
    else:
        print(f"Nothing was resolved. The owner does that, then `harness forward-port {r.key}`.")
    return 3


def _say_settled(r) -> int:
    print(f"FORWARD-PORT {r.key} settled: the owner chose that there is nothing to port. Say it on one line of the Hotfix's "
          "PR body, under `## Notes`, and of the handoff: `Forward-port: nothing to port, <why>`")
    return 0


def _files_on_base(r, since: str, head: str, base_sha: str) -> tuple[list[str], bool]:
    """(the files the Hotfix changed, whether the base has any of them)."""
    files = [name for name in core.git(r.root, "diff", "--name-only", "--no-renames", "-z", since, head).split("\0") if name]
    return files, not files or bool(core.git(r.root, "ls-tree", "--name-only", "-z", base_sha, "--", *files))


def cmd_choice(a) -> int:
    """`owner <T> forward-port nothing|bring`: record what the owner's token says about the Forward-port."""
    import owner_token  # it reads this module
    r = core.Run(a.key).require()
    at_once = a.question is not None
    given = owner_token.said(a.kind, a.text, a.note)
    mark = a.question if at_once else owner_token.question(r.state(), a.kind)
    proofs = diagnosis.reproductions(r)[1]  # before the state is held: it hashes the tree
    with owner_token.use(r, a.kind, given, {"question": mark}, at_once) as said:
        with owner_token.still_asked(r, a.kind, mark, at_once):
            _record(r, said["choice"], said["words"], said.get("via") or "owner-token", proofs)
    if settled(r.state()):
        return _say_settled(r)
    s = r.state()
    print(f"FORWARD-PORT {r.key} the owner chose to bring it to {r.config['repo']['base']}. "
          + (f"It waits on them again: {s.waiting_reason}" if waits(s) else f"Run `harness forward-port {r.key}`"))
    return 0


def _record(r, choice: str, words: str, via: str, proofs: list[dict]) -> None:
    """Write the choice and end the wait it answers. The caller holds the state."""
    s = r.state()
    if why := choice_problem(s, choice):
        raise core.Fail(f"{r.key}: {why}")
    values = {"forward_port_choice": choice}
    if choice == BRING and asks(s) and s.waiting_reason.startswith(CONFLICT):  # the conflict is still theirs to resolve
        what = s.waiting_reason.removesuffix(_question(r))
        values.update(waiting_reason=f"{what}. By hand: {_by_hand(s, root(r))}", waiting_since=core.now())
    elif waits(s):
        values.update(core.wait_ended(s))
    if choice == NOTHING:
        _not_applicable(r, words, proofs)
    r.set(**values)
    core.ask_next(r)
    what = "nothing to port" if choice == NOTHING else f"bring it to {r.config['repo']['base']}"
    r.journal("decided", f"Forward-port: the owner chose {what} ({via}): {words}")


def _not_applicable(r, words: str, proofs: list[dict]) -> None:
    """Record each Reproduction of the Hotfix as not applicable to the base, with the owner's reason."""
    path = r.dir / "verify" / "forward-port.jsonl"
    path.parent.mkdir(exist_ok=True)
    with path.open("a") as f:
        for proof in proofs:
            f.write(json.dumps({
                "item": proof["item"], "method": proof["method"], "result": "not-applicable", "tree": "", "cmd": "",
                "evidence": "", "note": f"nothing to port to {r.config['repo']['base']}: {words}", "at": core.now()}) + "\n")


def cmd_forward_port(a) -> int:
    r = core.Run(a.key).require()
    s = r.state()
    if not owed(s):
        raise core.Usage(f"{r.key} is not a Hotfix run: a Forward-port carries a Hotfix onto main")
    refused = diagnosis.build_problems(r)
    if r.dirty():
        refused.append("the Hotfix worktree has uncommitted changes")
    head = r.head()
    if head == s.must(core.State.base_sha):
        refused.append("the Hotfix has no commit to carry yet")
    if refused:
        raise core.Fail("; ".join(refused))
    if settled(s):
        return _say_settled(r)
    port = _make_worktree(r)
    s = r.state()
    if _dirty(port):
        raise core.Fail(f"{port} has uncommitted changes or an unfinished cherry-pick: commit them first")
    picked = s.forward_port_picked
    if picked != head:
        since = picked or s.must(core.State.base_sha)
        if core.git_run(r.root, "merge-base", "--is-ancestor", since, head).returncode:
            raise core.Fail(f"the Hotfix history was rewritten since {since[:12]} was carried over: "
                         f"remove {port} and its branch with the owner, then run this again")
        span = f"{since}..{head}"
        if core.git(r.root, "rev-list", "--merges", span):
            raise core.Fail("the Hotfix has a merge commit, which cannot be cherry-picked as it is")
        # New commits since this same pick conflicted are the owner's own resolution.
        resolved = s.forward_port_conflict == head and s.forward_port_conflict_at != _head(port)
        if not resolved:
            before = _head(port)
            p = core.git_run(port, "cherry-pick", "--allow-empty", "--keep-redundant-commits", span)
            if p.returncode:
                files = core.git(port, "diff", "--name-only", "--diff-filter=U").split()
                core.git(port, "cherry-pick", "--abort", check=False)
                if not files:
                    raise core.Usage(f"git cherry-pick failed: {p.stderr.strip()}")
                return _wait(r, port, head, f"{CONFLICT} in {', '.join(files)}")
            files, there = _files_on_base(r, since, head, before)
            if _undecided(s) and not there:  # it applies, but to a main that may never have had the code
                core.git(port, "reset", "--quiet", "--hard", before)
                names = ", ".join(files[:5]) + (f" and {len(files) - 5} more" if files[5:] else "")
                return _wait(r, port, head, f"{NOT_THERE}{r.config['repo']['base']} has none of the changed files ({names})")
        r.set(forward_port_picked=head, forward_port_conflict="")
        r.journal("decided", f"Forward-port carries {span[:12]}..{head[:12]} in {port}")
    core.release_wait(r, (CONFLICT, NOT_THERE))
    print(f"FORWARD-PORT {r.key}\nFORWARD_PORT_ROOT={port}")
    return 0


def rows(r) -> list[dict]:
    path = r.dir / "verify" / "forward-port.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def latest(r) -> dict[str, dict]:
    """Each item's last Reproduction on the Forward-port's tree as it is now."""
    port = root(r)
    if not port or not port.exists():
        return {}
    tree = core.git(port, "rev-parse", "HEAD^{tree}")
    return {row["item"]: row for row in rows(r) if row["tree"] == tree}


def prove(a) -> int:
    """`prove --reproduction --forward-port`: red on main as it was, green on the Forward-port."""
    r = core.Run(a.key).require()
    if not a.reproduction:
        raise core.Usage("--forward-port proves the Reproduction there: pass --reproduction")
    if not owed(r.state()):
        raise core.Usage(f"{r.key} is not a Hotfix run")
    items = {i["id"]: i for i in core.parse_intent(r.dir / "intent.md")}
    if a.item not in items:
        raise core.Usage(f"{a.item} is not an acceptance item in intent.md ({', '.join(items)})")
    if a.method != items[a.item]["method"] and a.result != "not-verified":
        raise core.Fail(f"{a.item} is planned as [{items[a.item]['method']}]; a [{a.method}] proof would relabel it")
    if a.result == "not-verified" and not a.note:
        raise core.Usage("not-verified needs --note with the reason")
    if a.cmd and a.result:
        raise core.Usage("--cmd decides the result itself; drop --result")
    method = a.method.split(":")[0]
    diagnosis.check_reproduction_args(r, a, method)
    problems = current_problems(r)
    if problems:
        raise core.Fail("; ".join(problems))
    s, port = r.state(), root(r)
    tree = core.git(port, "rev-parse", "HEAD^{tree}")
    ad = core.adapter(r)
    redact = core.adapter_redact(ad, r)
    scrub = redact or (lambda text: text)
    row = {"item": a.item, "method": a.method, "result": a.result, "tree": tree, "cmd": "",
           "evidence": "", "note": a.note or "", "at": core.now()}
    if a.cmd:
        regex = r.config["commands"].get("tests_ran_regex", "") if method in ("unit", "e2e") else ""
        before_log = r.dir / "verify" / f"{a.item}-main-before-{tree[:12]}.log"
        before, unseen = diagnosis.run_on_ref(
            r, a.cmd, before_log, regex, ad, core.METHOD_STEP[method], redact,
            sha=s.must(core.State.forward_port_base_sha), label="main-before", where="main", tests_from=port)
        log = r.dir / "verify" / f"{a.item}-forward-port-{tree[:12]}.log"
        if method == "api":
            res, row["calls"] = api_calls.run(r, a.cmd, port, log, ad, redact,
                                              expand=lambda cmd, run: core._expand_at(cmd, run, port))
            why = api_calls.problem(row["calls"])
            if why and not res["exit"]:
                raise core.Fail(f"{a.item}: {why} (output: {log})")
        else:
            res = core.run_command(core._expand_at(a.cmd, r, port), port, log, regex, ad.count_tests, redact=redact)
        row.update(cmd=scrub(res["cmd"]), evidence=str(log), before=before,
                   result="fail" if res["exit"] else "not-verified" if unseen else "pass",
                   note=res.get("why", "the command fails on the Forward-port") if res["exit"] else unseen)
        # It ran cleanly on main without the fix and passed: there was nothing to fix there.
        row["never_on_main"] = not res["exit"] and before["passed"]
    elif a.result != "not-verified":
        raise core.Usage("a Reproduction is proven by running it: --cmd, or --result not-verified with --note")
    row["note"] = scrub(row["note"])
    with (r.dir / "verify" / "forward-port.jsonl").open("a") as f:
        f.write(json.dumps(row) + "\n")
    print(f"PROOF {a.item} forward-port {row['result']} [{a.method}] on {tree[:12]}"
          f"{' · ' + row['note'] if row['note'] else ''}{' → ' + row['evidence'] if row['evidence'] else ''}")
    if "before" in row:
        print(f"MAIN-BEFORE {row['before']['sha'][:12]} exit {row['before']['exit']} → {row['before']['log']}")
    return 1 if row["result"] == "fail" else 0


def reproduction_problems(r) -> list[str]:
    """Every item the Hotfix reproduced is proven again on the Forward-port, or recorded not-verified."""
    found = latest(r)
    wanted = {p["item"] for p in diagnosis.reproductions(r)[1]}
    missing = sorted(wanted - set(found)) if found else sorted(wanted) or ["A1"]
    out = [f"{item}: no Forward-port Reproduction on this tree: `harness prove {r.key} {item} --method <m> "
           "--reproduction --forward-port --cmd \"<the check>\"`" for item in missing]
    return out + [f"{item}: the Forward-port Reproduction fails ({row['note']})"
                  for item, row in found.items() if row["result"] == "fail"]


def body_items(r) -> list[dict]:
    """The items whose proof the Forward-port PR has to show."""
    found = latest(r)
    return [i for i in core.parse_intent(r.dir / "intent.md") if i["id"] in found]


def pr_view(r) -> dict | None:
    url, port = r.state().forward_port_pr, root(r)
    if not url:
        return None
    where = port if port and port.exists() else r.main
    p = core.gh("pr", "view", url, "--json", "isDraft,body,state,url,headRefOid", cwd=where)
    return json.loads(p.stdout) if p.returncode == 0 else None


def _body_problems(r, body: str) -> list[str]:
    import pull_request  # it reads this module, so not at load time
    return pull_request.pr_body_problems(r, body, forward=True)


def open_pr(a, r, body_file: Path) -> int:
    """`pr --forward-port`: the second draft PR, onto main."""
    s = r.state()
    if not owed(s):
        raise core.Usage(f"{r.key} is not a Hotfix run: only a Hotfix has a Forward-port PR")
    body = body_file.read_text()
    problems = diagnosis.build_problems(r)
    if not s.pr:
        problems.append("open the Hotfix PR first (`harness pr` without --forward-port)")
    unready = current_problems(r)
    problems += unready or reproduction_problems(r)
    if not unready:
        problems += _body_problems(r, body)
    problems += probes.pasted_problems(r, f"{a.title}\n{body}", "the PR title or body")
    if problems:
        print("PR REFUSED:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    port, branch = root(r), s.must(core.State.forward_port_branch)
    core.git(port, "push", "--quiet", "-u", r.config["repo"]["remote"], branch)
    url = s.forward_port_pr
    if url:
        p = core.gh("pr", "edit", url, "--body-file", str(body_file), cwd=port)
        if p.returncode != 0:
            raise core.Usage(f"gh pr edit failed: {p.stderr.strip()}")
        print(f"PR UPDATED {url}")
        return 0
    p = core.gh("pr", "create", "--draft", "--base", r.config["repo"]["base"], "--head", branch,
                "--title", a.title, "--body-file", str(body_file), cwd=port)
    if p.returncode != 0:
        raise core.Usage(f"gh pr create failed: {p.stderr.strip()}")
    url = p.stdout.strip().splitlines()[-1]
    r.set(forward_port_pr=url)
    r.journal("shipped", f"draft Forward-port PR {url}")
    print(f"PR DRAFT {url}")
    return 0


def body_problems(r, body: str) -> list[str]:
    """What the Hotfix's own PR body must say when no Forward-port follows."""
    if not settled(r.state()) or SAYS_NOTHING.search(body):
        return []
    return ["the PR body must say it, on one line: Forward-port: nothing to port, <why>"]


def done_problems(r) -> list[str]:
    if settled(r.state()):
        return []
    problems = current_problems(r)
    if problems:
        return problems
    problems = reproduction_problems(r)
    v = pr_view(r)
    if not v:
        return problems + [f"no Forward-port PR recorded (`harness pr {r.key} --forward-port`)"]
    if not v.get("isDraft"):
        problems.append("the Forward-port PR is not a draft")
    if v.get("headRefOid") and v["headRefOid"] != _head(root(r)):
        problems.append("the Forward-port PR head is not its final HEAD: push it")
    body = v.get("body", "")
    problems += probes.pasted_problems(r, body, "the Forward-port PR body")
    return problems + _body_problems(r, body)


def disclosure_problems(r, handoff: str) -> list[str]:
    if not owed(r.state()):
        return []
    if settled(r.state()):
        return [] if SAYS_NOTHING.search(handoff) else [
            "the handoff must say it, on one line: Forward-port: nothing to port, <why>"]
    found = latest(r).values()
    out = []
    if any(row.get("never_on_main") for row in found):
        if not re.search(r"(?i)never had the bug", handoff):
            out.append("the handoff must say it, on one line: Forward-port: main never had the bug")
    if any(row["result"] == "not-verified" and not row.get("never_on_main") for row in found):
        if not re.search(r"(?im)forward[- ]port\b[^.;\n]*\bnot[- ]verified", handoff):
            out.append("the handoff must disclose it, on one line: the Forward-port Reproduction is not-verified")
    return out


def cleanup_problems(r, closed: bool) -> list[str]:
    """Why the Forward-port may not be removed yet. Checked before anything is."""
    s, port = r.state(), root(r)
    if not port:
        return []
    out = []
    if s.forward_port_pr:
        state = (pr_view(r) or {}).get("state", "NONE")
        if state != "MERGED" and not (closed and state == "CLOSED"):
            out.append(f"Forward-port PR state is {state}: cleanup runs after both are merged")
    elif port.exists() and not closed and _commits(port, f"{s.must(core.State.forward_port_base_sha)}..HEAD"):
        out.append(f"{port} has commits and no PR: " + (
            "the owner chose that there is nothing to port, so look, then pass --closed" if settled(s) else
            f"`harness pr {r.key} --forward-port`, or pass --closed"))
    if port.exists() and _dirty(port):
        out.append(f"worktree {port} has uncommitted changes: look before removing")
    return out


def cleanup(r) -> None:
    port, branch = root(r), r.state().forward_port_branch
    if port and port.exists():
        core.git(r.main, "worktree", "remove", str(port))
    if branch:
        core.git(r.main, "worktree", "prune")
        core.git(r.main, "branch", "-D", branch, check=False)


def register(sub) -> None:
    s = sub.add_parser("forward-port", help="carry a Hotfix onto main: a second worktree and a cherry-pick")
    s.add_argument("key")
    s.set_defaults(fn=cmd_forward_port)
