"""The Proofs a run lists in its PR, so CI can replay them (ADR 0007).

The Proof rows are on the owner's machine. `harness pr` puts what a replay needs into a hidden block of the PR's body:
each item, its method, its command and the lines it cites. No output, no note and no evidence goes in. Anyone who can
read the PR can read the block, so a command that looks like it holds a secret is left out. The Verifier replays that
one itself.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import ci_workflow
import core
import probes
import replay
import verify_index
from secret_text import redact_auth

OPEN = "<!-- harness-proofs "
BLOCK = re.compile(r"[ \t]*<!-- harness-proofs (.*?)-->[ \t]*\r?\n?", re.S)
BODY_LIMIT = 65_000  # GitHub refuses a body over 65,536 characters
# What a row says when there is nothing to replay in CI.
ATTESTED, UNVERIFIED, LEFT_OUT, FAILED, MISSING = "run-attested", "not-verified", "left-out", "failed", "missing"
STATES = (ATTESTED, UNVERIFIED, LEFT_OUT, FAILED, MISSING)

_NAME = r"(?:secret|token|passw(?:or)?d|pwd|api[_-]?key|access[_-]?key|private[_-]?key|credential|authorization|cookie|session[_-]?id)"
SECRET_NAME = re.compile(_NAME, re.I)
# Wider than the patterns for files: a command left out by mistake costs one local replay.
_SHAPES = [re.compile(p) for p in (
    *(pattern for pattern, _ in core.SECRET_VALUES),
    r"\*\*\*",                                                          # the run itself took something out
    r"://[^/\s:@'\"]+:[^/\s@'\"]+@",                                    # a password in a URL
    r"(?:^|\s)(?:-u|--user|--proxy-user)[ =]?\S+:\S",                   # curl -u name:password
    rf"(?i)--?[\w-]*{_NAME}[\w-]*[ =]\S",                               # --token x
    rf"(?i){_NAME}[\w-]*['\"]?\s*(?:=|:(?!:))\s*\S",                    # TOKEN=x, "X-Api-Key: x"
    r"\beyJ[\w-]{10,}\.",                                               # a JWT
    r"(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[a-z])(?=[\w-]*[A-Z])[\w-]{24,}(?![\w-])",  # a long mixed word
    r"(?i)(?<!\w)[0-9a-f]{32,}(?!\w)",
)]
_VARIABLES = re.compile(r"\$\{?([A-Za-z_]\w*)")


def _known_secrets(main: Path, config: dict) -> set[str]:
    """Secret values this machine holds: in variables with a secret's name, and in the untracked files a worktree gets.

    They are only compared with, and never printed.
    """
    found = {value for name, value in os.environ.items() if SECRET_NAME.search(name)}
    extra = config.get("secrets", {}).get("patterns") or []
    for rel in config["worktree"].get("copy", []):
        path = main / rel
        if not core.is_secret(rel, [extra] if isinstance(extra, str) else extra) or not path.is_file():
            continue
        for line in path.read_text(errors="replace").splitlines():
            found.add(line.partition("=")[2].strip().strip("'\""))
    return {value for value in found if len(value) >= 6}


def withheld(run: core.Run, config: dict, cmd: str, known: set[str]) -> bool:
    """Whether the command stays out of the PR: it may hold a secret, or reads one that CI does not have."""
    return bool(any(shape.search(cmd) for shape in _SHAPES) or redact_auth(cmd) != cmd
                or any(value in cmd for value in known)
                or any(SECRET_NAME.search(name) for name in _VARIABLES.findall(cmd))
                or probes.pasted_problems(run, cmd, "the command"))


def rows(claimed: core.Run, claims: replay.Claims, config: dict) -> list[dict]:
    """What the PR says about each Proof. The Verifier makes the same rows again, to see what CI has replayed."""
    ad, known, out = core.load_adapter(core.adapter_name(config)), _known_secrets(claimed.main, config), []
    for it in claims.items:
        for companion in (False, True):
            row = claims.rows.get((it["id"], companion))
            if row is None and companion:
                continue
            planned = "e2e" if companion else it["method"]
            said = {"item": it["id"], "method": planned, **({"companion": True} if companion else {})}
            cmd = (row or {}).get("replay") or (row or {}).get("cmd") or ""
            if not companion and it["id"] in claims.device:
                said["state"] = ATTESTED
            elif not row:
                said["state"] = MISSING
            elif row.get("result") == "not-verified":
                said["state"] = UNVERIFIED
            elif row.get("result") != "pass" or row.get("method") != planned:
                said["state"] = FAILED
            elif verify_index.why_not_replayed(row, config, ad):
                said["state"] = ATTESTED
            elif cmd and withheld(claimed, config, cmd, known):
                said["state"] = LEFT_OUT
            else:
                if cmd:
                    said["cmd"] = cmd
                if planned == "static":
                    said["at"] = [f"{c['path']}:{c['line']}" for c in row.get("cites") or []]
            out.append(said)
    return out


def digest(row: dict) -> str:
    return hashlib.sha256(json.dumps(row, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def name(row: dict) -> str:
    return replay.row_name(row["item"], bool(row.get("companion")))


# ---------------------------------------------------------------- the block in the body

def strip(body: str) -> str:
    """The body as a reader sees it. Every gate that reads the body reads this."""
    return BLOCK.sub("", body)


def block(listed: list[dict]) -> str:
    text = json.dumps(listed, separators=(",", ":"))
    return OPEN + text.replace("<", "\\u003c").replace(">", "\\u003e") + " -->"  # so no command can end the comment


def with_block(r: core.Run, body: str) -> str:
    """The body with this run's Proofs, when the base has the CI workflow. Without it nothing reads them."""
    body = strip(body)
    if not ci_workflow.on_base(r):
        return body
    full = f"{body.rstrip()}\n\n{block(rows(r, replay.read_claims(r), r.config))}\n"
    if len(full) > BODY_LIMIT:
        print("WARN the PR body has no room for the Proofs, so CI cannot replay them. The Verifier will")
        return body
    return full


def read(body: str) -> list[dict] | None:
    """The rows in a PR's body, or None without a block. `core.Fail` when it is not one `harness pr` writes."""
    found = BLOCK.findall(body)
    if not found:
        return None
    try:
        listed = json.loads(found[0])
        good = len(found) == 1 and all(
            re.fullmatch(r"A\d+", row["item"]) and row["method"].split(":")[0] in core.METHODS
            and re.fullmatch(r"[\w:.-]+", row["method"]) and row.get("state", LEFT_OUT) in STATES
            and isinstance(row.get("cmd", ""), str) and all(isinstance(at, str) for at in row.get("at", []))
            for row in listed)
    except (ValueError, KeyError, TypeError, AttributeError):
        good = False
    if not good or len({name(row) for row in listed}) != len(listed):
        raise core.Fail("the PR's Proof block cannot be read: run `harness pr` again")
    return listed


def claims(listed: list[dict]) -> tuple[replay.Claims, dict[str, dict]]:
    """The same rows as something to replay, and the ones that are settled without a replay."""
    items, found, done = {}, {}, {}
    for row in listed:
        companion, state = bool(row.get("companion")), row.get("state", "")
        items.setdefault(row["item"], {"id": row["item"], "method": row["method"], "areas": []})
        found[row["item"], companion] = {
            "result": "pass", "method": row["method"], "cmd": row.get("cmd", ""), "replay": row.get("cmd", ""),
            "note": ", ".join(f"`{at}`" for at in row.get("at", []))}
        if state:
            done[name(row)] = {"item": row["item"], "method": row["method"], "areas": [], "why": "", "log": "", "cmd": "",
                               **({"companion": True} if companion else {}),
                               "result": replay.FAIL if state in (FAILED, MISSING) else state.upper()}
    return replay.Claims(list(items.values()), found), done
