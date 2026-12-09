"""An owner `fix` has to start from a check that failed before it.

Recording the fix pins the PR head in `fix_from_sha`, one sha per fix, in order. A fix is open until the
next delivery (`fix_closed` counts the settled ones). `h` is the harness module.
Investigate runs keep their own Reproduction rules, against the deployed ref.
"""
from __future__ import annotations

import json
import re

import diagnosis

NOT_SEEN = "did not reproduce before the fix"


def pins(state: dict) -> list[str]:
    return [sha for sha in state.get("fix_from_sha", "").split(",") if sha]


def open_fixes(state: dict) -> dict[int, str]:
    """Fix number (from 1) → the PR head it was reported against."""
    if diagnosis.investigates(state):
        return {}
    closed = int(state.get("fix_closed") or 0)
    return {n: sha for n, sha in enumerate(pins(state), 1) if n > closed}


def record(h, r) -> None:
    """Pin the PR head as it is now. A run with no PR has nothing a fix was reported against."""
    state = r.state()
    if diagnosis.investigates(state) or not state.get("pr"):
        return
    view = h.pr_view(r) if r.root.exists() else None
    sha = (view or {}).get("headRefOid") or ""
    remote = r.config["repo"]["remote"]
    missing = lambda: h.run(["git", "-C", str(r.main), "cat-file", "-e", f"{sha}^{{commit}}"]).returncode  # noqa: E731
    if not sha or missing():  # pushed from elsewhere, or gh did not say
        h.git(r.main, "fetch", "--quiet", remote, state["branch"], check=False)
        sha = sha or h.git(r.main, "rev-parse", "--verify", "--quiet",
                           f"refs/remotes/{remote}/{state['branch']}", check=False)
    if not sha or missing():
        raise h.Fail(f"cannot read the head of {state['pr']}, so the fix has no tree to reproduce on")
    r.set(fix_from_sha=",".join([*pins(state), sha]))


def close(r) -> None:
    state = r.state()
    if pins(state):
        r.set(fix_closed=len(pins(state)))


def _latest(h, r) -> dict[int, dict]:
    """Each fix's last Reproduction on this build."""
    build = r.build_id()
    return {p["fix"]: p for p in h.proofs(r) if p.get("fix") and p["build"] == build}


def target(h, r, asked: int | None) -> tuple[int, str]:
    """The fix a `prove --reproduction` speaks for: the one named, else the oldest still unproven."""
    opened = open_fixes(r.state())
    if asked is not None:
        if asked not in opened:
            raise h.Usage(f"{asked} is not an open owner fix ({', '.join(map(str, opened))})")
        return asked, opened[asked]
    done = _latest(h, r)
    n = next((n for n in opened if n not in done or done[n]["result"] == "fail"), max(opened))
    return n, opened[n]


def refuse_shared_check(h, r, n: int, cmd: str) -> None:
    """One fix's check cannot be another's."""
    for p in h.proofs(r):
        other = p.get("fix")
        if other and other != n and other in open_fixes(r.state()) and h.selection(p["cmd"]) == h.selection(cmd):
            raise h.Fail(f"this command is fix {other}'s Reproduction: give fix {n} a check of its own, "
                         f"or name the fix with --owner-fix {other}")


def run_before(h, r, a, sha: str, log, regex: str, ad, step: str, redact) -> tuple[dict, str]:
    """Run the Reproduction on the pinned head. Returns (what ran, why it showed no failure or '')."""
    ran, why = diagnosis.run_on_ref(h, r, a, log, regex, ad, step, redact, sha=sha,
                                    label="before-fix", where="the head before the fix")
    if ran.pop("passed"):
        why = NOT_SEEN
    return ran, why


def problems(h, r) -> list[str]:
    done = _latest(h, r)
    out = []
    for n in open_fixes(r.state()):
        row = done.get(n)
        if not row:
            out.append(f"fix {n}: no Reproduction proof on build {r.build_id()[:12]}: `harness prove {r.key} <item> "
                       f"--method <m> --reproduction --owner-fix {n} --cmd \"<the check>\"`")
        elif row["result"] == "fail":
            out.append(f"fix {n}: the Reproduction fails on this build ({row['note']})")
    return out


def disclosure_problems(h, r, handoff: str) -> list[str]:
    done = _latest(h, r)
    out = []
    for n in open_fixes(r.state()):
        if done.get(n, {}).get("result") != "not-verified":
            continue
        named = any(re.search(rf"(?i)\bfix {n}\b", line) and re.search(r"(?i)reproduction", line)
                    and re.search(r"(?i)not[- ]verified", line) for line in handoff.splitlines())
        if not named:
            out.append(f"the handoff must disclose it, on one line: the Reproduction of fix {n} is not-verified")
    return out
