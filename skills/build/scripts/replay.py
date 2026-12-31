"""Replaying a run's Proofs on the PR head (ADR 0007).

The run's rows say which command proves which item. The Verifier runs each one again in its own worktree,
against a server it started itself. A row it cannot replay is Run-attested (`verify_index.why_not_replayed`).

A replay shows that the command passes on the PR head. Whether the command tests what the item claims is
for a reviewer to say.
"""
from __future__ import annotations

import contextlib
import copy
import os
import re
import shlex
from pathlib import Path
from typing import NamedTuple

import api_calls
import core
import same_command
import verify_index

PASS, FAIL, ATTESTED, UNVERIFIED = "PASS", "FAIL", "RUN-ATTESTED", "NOT-VERIFIED"


def template(r: core.Run, cmd: str) -> str:
    """The command with this run's own worktree and ports as placeholders again, so another tree can run it."""
    s = r.state()
    root = s.worktree
    if root and shlex.quote(root) == root:
        cmd = re.sub(rf"{re.escape(root)}(?![\w.-])", "{root}", cmd)
    for slot in core.slots():
        if slot.port and s.saved(slot.key):
            cmd = re.sub(rf"(?i)\b(localhost|127\.0\.0\.1):{s.saved(slot.key)}(?!\d)", lambda m: f"{m[1]}:{slot.token}", cmd)
    return cmd


class Servers:
    """The adapter's server on one tree, one at a time, started when a Proof or a check first needs it."""

    def __init__(self, c: core.Run, ad, where: str = "the PR head"):
        self.where = where
        self.run, self.ad = copy.copy(c), ad  # the copy shares `c`'s state, so a command sees the ports
        self.run.key = f"{c.key}-verify"  # the port ledger holds the run's own server under the run's key
        self.up, self.stack = "", contextlib.ExitStack()
        self.broken: dict[str, str] = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stack.close()

    def problem(self, config: dict, method: str) -> str:
        """Start what this method needs. Why it did not start, or ''. An adapter with none to offer is no problem."""
        kind = method if method.startswith("mock:") else "server"
        if self.up == kind or not self.ad.serves(config, method):
            return ""
        if kind not in self.broken:
            self.stack.close()
            self.up = ""
            try:
                self.stack.enter_context(self.ad.server(self.run, method))
                self.up, self.broken[kind] = kind, ""
            except (core.Fail, core.Usage) as e:
                self.broken[kind] = f"its server did not start on {self.where}: {e}"
        elif not self.broken[kind]:  # it ran before and made room for another
            del self.broken[kind]
            return self.problem(config, method)
        return self.broken[kind]


def _unset(cmd: str) -> str:
    names = dict.fromkeys(re.findall(r"\$\{?([A-Za-z_]\w*)", cmd))
    missing = [n for n in names if n not in os.environ and not re.search(rf"\b(?:{n}=|for {n} |read {n}\b)", cmd)]
    return f"; the command reads {', '.join('$' + n for n in missing)}, not set where the Verifier runs" if missing else ""


class NotShown(Exception):
    """The Proof does not hold here, and that does not show it is false: something on this machine was missing."""


def environment(ad, step: str, output: str, c: core.Run) -> bool:
    """Whether a failed command says that the machine failed, and not the code."""
    return core.classify_failure(ad, step, output, c) in ("ENV_FLAKY", "ENV_BLOCKED", "UNVERIFIABLE")


def run_command(c: core.Run, root: Path, row: dict, log: Path, servers: Servers, ad) -> str:
    """Run one Proof's command on the PR head. Why it is false there, or ''. `NotShown` when nobody can tell."""
    cmd, method = row.get("replay") or row["cmd"], row["method"]
    base = method.split(":")[0]
    if same_command.checks_nothing(cmd):
        return "its command checks nothing"
    slots = core.server_slots(cmd)
    regex = c.config["commands"].get("tests_ran_regex", "") if base in ("unit", "e2e") else ""
    if base in ("unit", "e2e") and not regex:
        raise NotShown("the base sets no tests_ran_regex, so nothing shows that a test ran")
    if slots or base in ("api", "mock", "e2e"):
        why = servers.problem(c.config, method)
        if why and (slots or base != "e2e"):
            raise NotShown(why)
    redact = core.adapter_redact(ad, c)
    try:
        if base == "api":
            res, calls = api_calls.run(c, cmd, root, log, ad, redact)
            if res["exit"] == 0 and not api_calls.reached(calls, c.state().api_port):
                raise NotShown("it got no answer from the server the Verifier started on the PR head")
        else:
            res = core.run_command(core.expand(cmd, c), root, log, regex, ad.count_tests, redact=redact)
    except core.Usage as e:
        raise NotShown(str(e))
    if res["exit"] == 0:
        return ""
    unset, why = _unset(cmd), res.get("why") or f"exit {res['raw_exit']}"
    if unset or res.get("did_not_run") or environment(ad, core.METHOD_STEP.get(base, "test"), log.read_text(), c):
        raise NotShown(why + unset)
    return why


def cited(root: Path, row: dict, scrub) -> str:
    """Why a static Proof's citations do not hold on the PR head, or ''."""
    cites, missing = core.find_citations(root, row.get("note") or "")
    if missing:
        return f"not on the PR head: {', '.join(missing)}"
    if not cites:
        return "it cites no line that is on the PR head"
    read = {(c["path"], c["line"]): c["text"] for c in row.get("cites") or []}
    moved = [f"{c['path']}:{c['line']}" for c in cites
             if (c["path"], c["line"]) in read and read[c["path"], c["line"]] != scrub(c["text"])]
    return f"changed since the run read it: {', '.join(moved)}" if moved else ""


def replay_row(c: core.Run, root: Path, it: dict, row: dict, servers: Servers, ad) -> dict:
    """What the Verifier says about one item's latest row. `refuted`: the run recorded a pass, and it is false here."""
    companion = bool(row.get("companion"))
    planned = "e2e" if companion else it["method"]
    scrub = core.adapter_redact(ad, c) or (lambda text: text)
    out = {"item": it["id"], "method": planned, "areas": it["areas"], "result": FAIL, "why": "", "log": "",
           "cmd": scrub(str(row.get("replay") or row.get("cmd") or ""))}
    if companion:
        out["companion"] = True
    if row.get("result") == "not-verified":
        return {**out, "result": UNVERIFIED, "why": str(row.get("note") or "")}
    if row.get("result") != "pass":
        return {**out, "why": "the run itself recorded a failure"}
    if row.get("method") != planned:
        return {**out, "why": f"it is planned as [{planned}] and recorded as [{row.get('method')}]"}
    why = verify_index.why_not_replayed(row, c.config, ad)
    if why:
        return {**out, "result": ATTESTED, "why": why}
    if planned == "static":
        out["why"] = cited(root, row, scrub)
    if out["cmd"] and not out["why"]:
        log = c.dir / "logs" / f"{it['id']}{'-companion' if companion else ''}.log"
        out["log"] = str(log)
        try:
            out["why"] = run_command(c, root, row, log, servers, ad)
        except NotShown as e:
            return {**out, "why": str(e)}
    return {**out, "refuted": True} if out["why"] else {**out, "result": PASS}


def twins(rows: list[dict], ad) -> list[str]:
    """Two items that rest on the same command. `prove` refuses this too; a row written by hand gets past it."""
    seen, out = {}, []
    for row in rows:
        if row["result"] == PASS and row["cmd"]:
            other = seen.setdefault(same_command.selection(row["cmd"], ad), row["item"])
            if other != row["item"]:
                out.append(f"{other} and {row['item']} rest on the same command")
    return out


class Claims(NamedTuple):
    """The Proofs a run claims. A row is found by its item and whether it is the companion."""
    items: list[dict]
    rows: dict[tuple[str, bool], dict]
    device: frozenset = frozenset()  # items with a passed device result


def read_claims(claimed: core.Run) -> Claims:
    """What the run folder says. `core.Fail` when it cannot be read."""
    import learn  # it reads `risk`, which reads `verify_index`
    try:
        items = core.parse_intent(claimed.dir / "intent.md")
        latest = {(row["item"], bool(row.get("companion"))): row for row in core.proofs(claimed)}
        for row in latest.values():  # a row from before `replay`, or one written by hand, may name the run's own tree
            if row.get("cmd") or row.get("replay"):
                row["replay"] = template(claimed, row.get("replay") or row["cmd"])
        passed = {item for item, row in learn.device_results(claimed.dir).items() if row.get("result") == "pass"}
    except (core.Fail, core.Usage, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise core.Fail(f"the run's Proofs cannot be read: {e}")
    return Claims(items, latest, frozenset(passed))


def row_name(item: str, companion: bool) -> str:
    return f"{item} companion" if companion else item


def replay_all(claims: Claims, c: core.Run, root: Path, done: dict[str, dict] | None = None) -> tuple[list[dict], list[str]]:
    """Replay every Proof the run claims, on the PR head at `root`: (a row for each, problems).

    `done` holds the rows a CI run has already replayed, by `row_name`. They are kept as they are.
    """
    ad, rows, problems, done = core.adapter(c), [], [], done or {}
    c.at(root)
    with Servers(c, ad) as servers:
        for it in claims.items:
            row = claims.rows.get((it["id"], False))
            if it["id"] in claims.device:
                # It took an Owner token, but the result is kept in the run's folder, so it counts as the run's word.
                rows.append({"item": it["id"], "method": it["method"], "areas": it["areas"], "result": ATTESTED,
                             "why": "a device result cannot be replayed", "log": "", "cmd": ""})
            elif not row:
                problems.append(f"{it['id']}: the run recorded no Proof")
            else:
                rows.append(done.get(it["id"]) or replay_row(c, root, it, row, servers, ad))
            beside = claims.rows.get((it["id"], True))
            if beside:
                rows.append(done.get(row_name(it["id"], True)) or replay_row(c, root, it, beside, servers, ad))
    problems += [f"{row['item']}{' companion' if row.get('companion') else ''}: the Proof does not hold on the PR head: "
                 f"{row['why']}" for row in rows if row["result"] == FAIL]
    return rows, problems + twins(rows, ad)


def body_problems(body: str, rows: list[dict]) -> list[str]:
    """What the PR has to tell the owner about these rows, and does not."""
    import risk  # it reads `verify_index`
    proof = core.sections(body).get("proof", "")
    attested = [row for row in rows if row["result"] == ATTESTED]
    out = verify_index.undisclosed(proof, dict.fromkeys(row["item"] for row in attested))
    for row in rows:
        if row["result"] == UNVERIFIED and not row.get("companion") and any(
                verify_index.line_says_pass(line) for line in verify_index.item_lines(proof, row["item"])):
            out.append(f"`## Proof` shows {row['item']} as PASS, and it is not verified")
    risky = [row["item"] for row in attested if row["areas"]]
    if risky and risk.too_shallow(body):
        out.append(f"Review depth must be `{risk.RISKY_FILES}` or higher: {', '.join(risky)} is Run-attested on a Risk area")
    return out
