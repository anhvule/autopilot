"""An owner `fix` starts from a check that failed before it.

The Owner token pins the PR head the owner was looking at. The fix is open until a Verification passes: the run
proves a Reproduction that fails on that head and passes on its own tree, or says why it cannot.

A pin is kept where the run cannot write (`verification.fixes`), per PR. The rows made here are in
`verify/owner-fix.jsonl`, apart from the run's Proofs, so a Reproduction nobody saw fail takes no item's pass away.
An Incident keeps its own Reproduction, against the deployed ref (`diagnosis.py`). None of this is asked of it.
"""
from __future__ import annotations

import json
import re

import core
import diagnosis
import replay
import same_command
import verification
import verify_index

NOT_SEEN = "it did not reproduce before the fix"
BEFORE = "the head before the fix"
SAY = {replay.UNVERIFIED: ("not-verified", r"\bnot[- ]verified\b"), replay.ATTESTED: ("Run-attested", r"\brun[- ]attested\b")}


# ---------------------------------------------------------------- the pins

def pin(r: core.Run) -> dict[str, str]:
    """What a `fix` token fixes besides the words: the PR and its head now. Nothing before a PR, or for an Incident."""
    state = r.state()
    if diagnosis.investigates(state) or not state.pr:
        return {}
    p = core.gh("pr", "view", state.pr, "--json", "headRefOid,headRefName", cwd=r.main)
    view = json.loads(p.stdout) if p.returncode == 0 else {}
    head = view.get("headRefOid") or ""

    def missing() -> bool:
        return core.git_run(r.main, "cat-file", "-e", f"{head}^{{commit}}").returncode != 0

    if head and missing() and view.get("headRefName"):  # somebody pushed it from another machine
        core.fetch(r.main, r.config["repo"]["remote"], view["headRefName"])
    if not head or missing():
        raise core.Fail(f"cannot read the head of {state.pr}, so the fix would have no commit to reproduce it on. Try again")
    return {"pr": state.pr, "head": head}


def record(r: core.Run, said: dict) -> None:
    """Keep the pin of a token that was just used. A token from an older version has none."""
    if said.get("head"):
        fix = _trusted(verification.add_fix, r.main, r.key, said["pr"], said["head"], said["words"])
        print(f"FIX {fix['n']} pinned at {fix['head'][:12]}: prove a Reproduction that fails there (references/after-pr.md)")


def _trusted(ask, *args):
    try:
        return ask(*args)
    except verification.Untrusted as e:
        raise core.Fail(str(e))


def open_fixes(r: core.Run, *prs: str) -> dict[int, dict]:
    """Number → pin of each fix on this run's PR that no Verification has passed yet."""
    named = {r.state().pr, *prs} - {""}
    return {fix["n"]: fix for fix in _trusted(verification.fixes, r.main, r.key)
            if fix["pr"] in named and not fix.get("closed")}


# ---------------------------------------------------------------- the run's side

def _rows(r: core.Run) -> list[dict]:
    """The rows that are whole. A damaged one counts as none, so its fix has to be proven again."""
    path, out = r.dir / "verify" / "owner-fix.jsonl", []
    for line in path.read_text(errors="replace").splitlines() if path.exists() else []:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("fix"), int) and all(
                isinstance(row.get(k), str) for k in ("build", "result", "method", "cmd", "note")):
            out.append(row)
    return out


def _why_not_replayed(row: dict, config: dict, ad) -> str:
    """A Reproduction runs on two trees, so it never uses a server of the harness: `{port}` is refused."""
    return verify_index.why_not_replayed(row, config, ad, own_server=True)


def latest(r: core.Run) -> dict[int, dict]:
    """Each fix's last row on this build."""
    build = r.build_fingerprint()
    return {row["fix"]: row for row in _rows(r) if row["build"] == build}


def _target(r: core.Run, opened: dict[int, dict], done: dict[int, dict], asked: int | None) -> int:
    """The fix a Reproduction is for: the one named, else the oldest with none that holds."""
    if not opened:
        why = "" if diagnosis.investigates(r.state()) else f"{r.key} is not an investigate run and "
        raise core.Usage(f"{why or 'this run '}has no open owner fix: only an Incident or an owner `fix` has a Reproduction")
    if asked is None:
        return next((n for n in opened if done.get(n, {}).get("result") in (None, "fail")), max(opened))
    if asked not in opened:
        raise core.Usage(f"{asked} is not an open owner fix ({', '.join(map(str, opened))})")
    return asked


def prove(r: core.Run, a, observe) -> int:
    """`prove --reproduction` for an owner fix: red on the pinned head, green on this tree."""
    if not a.reproduction:
        raise core.Usage("--owner-fix says which fix a Reproduction is for: pass --reproduction")
    done = latest(r)
    opened = open_fixes(r)
    n, method = _target(r, opened, done, a.owner_fix), a.method.split(":")[0]
    diagnosis.check_command(a, method, BEFORE)
    if a.evidence:
        raise core.Usage("a Reproduction is proven by running it, so it takes no --evidence")
    if a.cmd and a.result:
        raise core.Usage("--cmd decides the result itself; drop --result")
    if not a.cmd and not a.note:
        raise core.Usage("not-verified needs --note with the reason")
    build, ad = r.build_fingerprint(), core.adapter(r)
    redact = core.adapter_redact(ad, r)
    scrub = redact or (lambda text: text)
    row = {"fix": n, "item": a.item, "method": a.method, "result": "not-verified", "build": build, "evidence": "",
           "note": a.note or "", "cmd": "", "at": core.now()}
    if a.cmd:
        cmd = scrub(core.expand(a.cmd, r))
        for other, held in done.items():
            if other != n and other in opened and held["cmd"] and (
                    same_command.selection(held["cmd"], ad) == same_command.selection(cmd, ad)):
                raise core.Fail(f"this command is fix {other}'s Reproduction: give fix {n} a check of its own, "
                                f"or name the fix with --owner-fix {other}")
        regex = r.config["commands"].get("tests_ran_regex", "") if method in ("unit", "e2e") else ""
        logs = r.dir / "verify"
        # The old head first, so a simulator is left holding this run's build.
        before, unseen = diagnosis.run_on_ref(
            r, a.cmd, logs / f"fix{n}-before-on-{build[:12]}.log", regex, ad, core.METHOD_STEP[method], redact,
            sha=opened[n]["head"], label="before-fix", where=BEFORE)
        if before["passed"]:
            unseen = f"{NOT_SEEN}: {unseen}"
        log = logs / f"fix{n}-{build[:12]}.log"
        res = core.run_command(core.expand(a.cmd, r), r.root, log, regex, ad.count_tests, redact=redact)
        if regex:
            observe(r, ad, f"fix {n}", scrub(a.cmd), res, r)
        row.update(cmd=scrub(res["cmd"]), replay=scrub(replay.template(r, a.cmd)), evidence=str(log), before=before,
                   result="fail" if res["exit"] else "not-verified" if unseen else "pass",
                   note=res.get("why", f"exit {res['raw_exit']}") if res["exit"] else unseen)
    row["note"] = scrub(row["note"])
    with (r.dir / "verify" / "owner-fix.jsonl").open("a") as f:
        f.write(json.dumps(row) + "\n")
    print(f"PROOF fix {n} Reproduction {row['result']} [{a.method}] on {build[:12]}"
          f"{' · ' + row['note'] if row['note'] else ''}{' → ' + row['evidence'] if row['evidence'] else ''}")
    if "before" in row:
        carried = f" with {', '.join(row['before']['carried'])}" if row["before"]["carried"] else ""
        print(f"BEFORE-FIX {n} {row['before']['sha'][:12]} exit {row['before']['exit']}{carried} → {row['before']['log']}")
    said = _states(r, {n: row}).get(n)
    if said:
        print(f"SAY SO on one line of the PR's `## Proof`{' and of the handoff' if said == replay.UNVERIFIED else ''}: "
              f"The Reproduction of fix {n} is {SAY[said][0]}: <why>")
    return 1 if row["result"] == "fail" else 0


def problems(r: core.Run) -> list[str]:
    """Why an open fix is not settled on this build."""
    done, out = latest(r), []
    for n in open_fixes(r):
        row = done.get(n)
        if not row:
            out.append(f"fix {n}: no Reproduction proof on build {r.build_fingerprint()[:12]}: `harness prove {r.key} <item> "
                       f"--method <m> --reproduction --owner-fix {n} --cmd \"<the check>\"`")
        elif row["result"] == "fail":
            out.append(f"fix {n}: the Reproduction fails on this build ({row['note']})")
    return out


def _states(r: core.Run, rows: dict[int, dict]) -> dict[int, str]:
    """The fixes whose Reproduction is less than a pass anybody can repeat."""
    ad, out = core.adapter(r), {}
    for n, row in rows.items():
        if row["result"] == "not-verified":
            out[n] = replay.UNVERIFIED
        elif row["result"] == "pass" and _why_not_replayed(row, r.config, ad):
            out[n] = replay.ATTESTED
    return out


def states(r: core.Run) -> dict[int, str]:
    opened = open_fixes(r)
    return _states(r, {n: row for n, row in latest(r).items() if n in opened}) if opened else {}


def unsaid(text: str, found: dict[int, str], where: str) -> list[str]:
    """What this text has to tell the owner about these fixes, each on one line, and does not."""
    out = []
    for n, state in found.items():
        word, pattern = SAY[state]
        if not any(re.search(rf"(?i)\bfix {n}\b", line) and re.search(r"(?i)\breproduction\b", line)
                   and re.search(f"(?i){pattern}", line)
                   and not (state == replay.UNVERIFIED and verify_index.line_says_pass(line)) for line in text.splitlines()):
            out.append(f"{where} must say it, on one line: the Reproduction of fix {n} is {word}")
    return out


def body_problems(body: str, found: dict[int, str]) -> list[str]:
    return unsaid(core.sections(body).get("proof", ""), found, "`## Proof`")


def disclosure_problems(r: core.Run, handoff: str) -> list[str]:
    return unsaid(handoff, {n: s for n, s in states(r).items() if s == replay.UNVERIFIED}, "the handoff")


# ---------------------------------------------------------------- the Verifier's side

def verify(claimed: core.Run, c: core.Run, pr: str, head: str) -> tuple[list[dict], list[str]]:
    """Run each open fix's Reproduction on the PR head and on its pinned head: (a row for each, problems).

    `c` is the Candidate, which knows where the PR head left the base. CI has no pins, so this is always done here.
    """
    opened = open_fixes(claimed, pr)
    if not opened:
        return [], []
    last = {row["fix"]: row for row in _rows(claimed)}
    for row in last.values():
        row["replay"] = replay.template(claimed, str(row.get("replay") or row["cmd"]))
    ad, rows = core.adapter(c), []
    with core.worktree_at(c, head, "verify") as root:
        c.at(root)
        rows = [_judge(c, ad, root, fix, last.get(n)) for n, fix in opened.items()]
    out = [f"fix {row['fix']}: {row['why']}" for row in rows if row["result"] == replay.FAIL]
    seen: dict = {}
    for row in rows:
        if row["result"] in (replay.PASS, replay.ATTESTED) and row["cmd"]:
            other = seen.setdefault(same_command.selection(row["cmd"], ad), row["fix"])
            if other != row["fix"]:
                out.append(f"fix {other} and fix {row['fix']} rest on the same command")
    return rows, out


def _judge(c: core.Run, ad, root, fix: dict, row: dict | None) -> dict:
    """What the Verifier says about one fix. `refuted`: the run recorded a pass, and it is false here."""
    n, row = fix["n"], row or {}
    redact = core.adapter_redact(ad, c)
    cmd, method = row.get("replay") or "", str(row.get("method", ""))
    out = {"fix": n, "head": fix["head"], "item": row.get("item", ""), "method": method, "result": replay.FAIL, "why": "",
           "cmd": redact(cmd) if redact else cmd, "log": ""}
    if not row:
        return {**out, "why": "the run recorded no Reproduction"}
    if row.get("result") == "not-verified":
        return {**out, "result": replay.UNVERIFIED, "why": str(row.get("note") or "")}
    if row.get("result") != "pass":
        return {**out, "why": "the run itself recorded a failure"}
    base = method.split(":")[0]
    if base not in core.CMD_METHODS or not cmd or core.server_slots(cmd):
        return {**out, "why": "the Reproduction is no command that runs on two trees"}
    if same_command.checks_nothing(cmd):
        return {**out, "refuted": True, "why": "the Reproduction checks nothing"}
    regex = c.config["commands"].get("tests_ran_regex", "") if base in ("unit", "e2e") else ""
    why = _why_not_replayed(row, c.config, ad)
    if not why and base in ("unit", "e2e") and not regex:
        why = "the base sets no tests_ran_regex, so nothing shows that a test ran"
    if why:
        return {**out, "result": replay.ATTESTED, "why": why}
    step, logs = core.METHOD_STEP[base], c.dir / "logs"
    log, before = logs / f"fix{n}.log", logs / f"fix{n}-before.log"
    try:
        res = core.run_command(core.expand(cmd, c), root, log, regex, ad.count_tests, redact=redact)
        if res["exit"]:
            why = f"the Reproduction does not hold on the PR head: {res.get('why') or 'exit ' + str(res['raw_exit'])}"
            blamed = {} if replay.environment(ad, step, log.read_text(), c) else {"refuted": True}
            return {**out, **blamed, "why": why, "log": str(log)}
        ran, unseen = diagnosis.run_on_ref(c, cmd, before, regex, ad, step, redact,
                                           sha=fix["head"], label="before-fix", where=BEFORE)
    except (core.Fail, core.Usage) as e:
        return {**out, "result": replay.ATTESTED, "why": f"it could not run here: {e}"}
    out["log"] = str(before)
    if ran["passed"]:
        return {**out, "refuted": True, "why": f"the Reproduction passes on {BEFORE} {fix['head'][:12]}"}
    return {**out, "result": replay.ATTESTED if unseen else replay.PASS, "why": unseen}


def close(r: core.Run, rows: list[dict], head: str) -> None:
    """A Verification passed with these fixes in it. One the owner reported meanwhile stays open."""
    if rows:
        _trusted(verification.close_fixes, r.main, r.key, [row["fix"] for row in rows], head)
