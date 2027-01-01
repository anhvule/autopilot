"""The Verification store: what the Verifier found at one PR head, kept under the owner's home.

One JSON file per repo, ticket and PR head, with a keyed hash. The hash shows tampering. It is not the
boundary: a process that runs as the owner can read the key (ADR 0007). A record that is missing, altered
or about something else is never a pass.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path

import keychain

SERVICE = "harness-verifier"
PASS, FAIL = "pass", "fail"


def home() -> Path:
    return Path(os.environ.get("HARNESS_HOME") or Path.home() / ".harness") / "verifications"


def repo_id(main: Path) -> str:
    """The main checkout this is about: its folder's name, and a hash of its full path."""
    main = Path(main).resolve()
    return f"{re.sub(r'[^A-Za-z0-9._-]', '-', main.name)}-{hashlib.sha256(str(main).encode()).hexdigest()[:10]}"


def folder(main: Path, ticket: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9-]+", ticket):
        raise ValueError(f"not a run key: {ticket!r}")
    return home() / repo_id(main) / ticket


def record_path(main: Path, ticket: str, head: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{40,64}", head):
        raise ValueError(f"not a full commit sha: {head!r}")
    return folder(main, ticket) / f"{head}.json"


# ---------------------------------------------------------------- the keyed hash

def _key_file() -> Path:
    return home() / "key"


def stored_key() -> str:
    """The key from the Keychain, or from a private file where there is no Keychain. '' when neither has one."""
    found = keychain.secret(SERVICE)
    if found:
        return found
    try:
        return _key_file().read_text().strip()
    except OSError:
        return ""


def _make_key() -> str:
    key = secrets.token_hex(32)
    if keychain.store(SERVICE, key):
        return key
    path = _key_file()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:  # another Verifier made it first
        return path.read_text().strip()
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")
    return key


def _mac(record: dict, key: str) -> str:
    text = json.dumps({k: v for k, v in record.items() if k != "mac"}, sort_keys=True, separators=(",", ":"))
    return hmac.new(key.encode(), text.encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- reading and writing

def _write(main: Path, path: Path, record: dict) -> Path:
    record = {**record, "repo": repo_id(main), "saved_ns": time.time_ns()}
    record["mac"] = _mac(record, stored_key() or _make_key())
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2, sort_keys=True))
    os.replace(tmp, path)
    return path


def _read(path: Path) -> dict | None:
    """The record in this file, or None when its keyed hash does not match."""
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    key = stored_key()
    if not key or not isinstance(record, dict) or not hmac.compare_digest(str(record.get("mac", "")).encode(),
                                                                          _mac(record, key).encode()):
        return None
    return record


def save(main: Path, record: dict) -> Path:
    """Write one record, signed. A later Verification of the same head replaces it."""
    return _write(main, record_path(main, record["ticket"], record["head"]), record)


def load(main: Path, ticket: str, head: str) -> dict | None:
    """The record for this head, or None when there is none that can be trusted."""
    try:
        record = _read(record_path(main, ticket, head))
    except ValueError:
        return None
    about = (repo_id(main), ticket, head)
    return record if record and (record.get("repo"), record.get("ticket"), record.get("head")) == about else None


def history(main: Path, ticket: str) -> list[dict]:
    """Every record of this ticket that can be trusted, the last one saved at the end."""
    heads = [path.stem for path in folder(main, ticket).glob("*.json")]
    found = [record for record in (load(main, ticket, head) for head in heads) if record]
    return sorted(found, key=lambda record: record.get("saved_ns", 0))


def passing(main: Path, ticket: str, head: str) -> dict | None:
    record = load(main, ticket, head)
    return record if record and record.get("result") == PASS else None


# ---------------------------------------------------------------- the approved contract

CONTRACT = "contract"


def contract_path(main: Path, ticket: str) -> Path:
    store = folder(main, ticket)
    return store.parent / "_contracts" / f"{store.name}.json"  # no run key holds `_`, so no ticket's folder is this one


def approve_contract(main: Path, ticket: str, text: str, by: str) -> Path:
    """Keep this text as the contract the owner approved for the ticket. It replaces an earlier one."""
    return _write(main, contract_path(main, ticket), {"kind": CONTRACT, "ticket": ticket, "text": text, "by": by})


def approved_contract(main: Path, ticket: str) -> str:
    """The approved contract's text. '' when there is none that can be trusted."""
    try:
        record = _read(contract_path(main, ticket))
    except ValueError:
        return ""
    about = (repo_id(main), ticket, CONTRACT)
    if not record or (record.get("repo"), record.get("ticket"), record.get("kind")) != about:
        return ""
    return str(record.get("text") or "")


# ---------------------------------------------------------------- the approved config

CONFIG = "config"


def config_path(main: Path) -> Path:
    return home() / repo_id(main) / "_config.json"


def approve_config(main: Path, text: str) -> Path:
    """Keep this text as the config the owner approved for the repo. It replaces an earlier one."""
    return _write(main, config_path(main), {"kind": CONFIG, "text": text, "by": "owner"})


def approved_config(main: Path) -> str:
    """The approved config's text. '' when there is none that can be trusted."""
    record = _read(config_path(main))
    if not record or (record.get("repo"), record.get("kind")) != (repo_id(main), CONFIG):
        return ""
    return str(record.get("text") or "")


# ---------------------------------------------------------------- the owner's Waivers

WAIVERS = "waivers"


def _waivers_path(main: Path, ticket: str) -> Path:
    store = folder(main, ticket)
    return store.parent / "_waivers" / f"{store.name}.json"


def waive(main: Path, ticket: str, item: str, what: str, words: str) -> Path:
    """Keep the owner's Waiver of one item. `what` is the item as it read then."""
    items = {**waived(main, ticket), item: {"what": what, "words": words}}
    return _write(main, _waivers_path(main, ticket), {"kind": WAIVERS, "ticket": ticket, "items": items})


def waived(main: Path, ticket: str) -> dict[str, dict]:
    """Item id → `what` and `words` of each Waiver the owner recorded. Empty when the file cannot be trusted."""
    try:
        record = _read(_waivers_path(main, ticket))
    except ValueError:
        return {}
    about = (repo_id(main), ticket, WAIVERS)
    return record["items"] if record and (record.get("repo"), record.get("ticket"), record.get("kind")) == about else {}


# ---------------------------------------------------------------- the owner's fixes

FIXES = "fixes"


class Untrusted(Exception):
    """A file of this store is there, and its keyed hash does not match."""


def _fixes_path(main: Path, ticket: str) -> Path:
    store = folder(main, ticket)
    return store.parent / "_fixes" / f"{store.name}.json"


def fixes(main: Path, ticket: str) -> list[dict]:
    """Every fix the owner reported on a PR of this ticket: `n`, `pr`, `head`, `words`, and `closed` once verified.

    A file that cannot be trusted raises: read as empty, it would say that no fix has to be reproduced.
    """
    path = _fixes_path(main, ticket)
    if not path.exists():
        return []
    record = _read(path)
    if not record or (record.get("repo"), record.get("ticket"), record.get("kind")) != (repo_id(main), ticket, FIXES):
        raise Untrusted(f"{path} was changed by hand and cannot be trusted: it says which fixes have to be reproduced")
    return record["fixes"]


def _save_fixes(main: Path, ticket: str, found: list[dict]) -> None:
    _write(main, _fixes_path(main, ticket), {"kind": FIXES, "ticket": ticket, "fixes": found})


def add_fix(main: Path, ticket: str, pr: str, head: str, words: str) -> dict:
    """Pin one fix to the PR head the owner saw. Fixes of a ticket are numbered from 1."""
    found = fixes(main, ticket)
    fix = {"n": len(found) + 1, "pr": pr, "head": head, "words": words}
    _save_fixes(main, ticket, [*found, fix])
    return fix


def close_fixes(main: Path, ticket: str, numbers: list[int], head: str) -> None:
    """A Verification of `head` passed with these fixes in it."""
    _save_fixes(main, ticket, [{**fix, "closed": head} if fix["n"] in numbers else fix for fix in fixes(main, ticket)])


# ---------------------------------------------------------------- the token cap the owner raised by half

CAP_RAISE = "cap-raise"


def _raise_path(main: Path, ticket: str) -> Path:
    store = folder(main, ticket)
    return store.parent / "_raises" / f"{store.name}.json"


def raise_cap(main: Path, ticket: str, run: str, cap: int) -> None:
    """Keep the token cap the owner raised the ticket's run to. `run` is when the run says it started, for a reader only."""
    _write(main, _raise_path(main, ticket), {"kind": CAP_RAISE, "ticket": ticket, "run": run, "cap": cap})


def raised_cap(main: Path, ticket: str) -> int:
    """The token cap the owner raised the ticket's run to, or 0. Also 0 when the file cannot be trusted.

    It is the run's until `end_raise`. What the run's own state says, when it started too, changes nothing: a run can
    write that, and would have a second raise, or would lose the raised cap and go on past the old one for good.
    """
    try:
        path = _raise_path(main, ticket)
    except ValueError:  # not a run key, so nothing was raised
        return 0
    record = _read(path) if path.exists() else None
    about = (repo_id(main), ticket, CAP_RAISE)
    return record["cap"] if record and tuple(record.get(k) for k in ("repo", "ticket", "kind")) == about else 0


def end_raise(main: Path, ticket: str) -> None:
    """A new run of the ticket starts, so it has a raise of its own. Autopilot calls this when it claims the ticket for one."""
    _raise_path(main, ticket).unlink(missing_ok=True)


# ---------------------------------------------------------------- Owner tokens

TOKEN = "owner-token"
TOKEN_NS = 15 * 60 * 10 ** 9
ANSWER_WAIT = 10  # seconds. An answer takes under one, or two on a busy machine. Tower's loop waits here too


def _tokens(main: Path, ticket: str) -> Path:
    store = folder(main, ticket)
    return store.parent / "_tokens" / store.name


def add_token(main: Path, ticket: str, verb: str, details: dict, by: str) -> dict:
    """Keep a new token: one verb on one ticket, with what the owner said."""
    token = {"kind": TOKEN, "ticket": ticket, "id": secrets.token_hex(8), "verb": verb, "details": details, "by": by}
    _write(main, _tokens(main, ticket) / f"{token['id']}.json", token)
    return token


@contextlib.contextmanager
def one_answer(main: Path, ticket: str):
    """One answer to this ticket at a time: the next waits here until this one is over. A process that dies lets go.
    One that hangs does not, so after ANSWER_WAIT this raises TimeoutError."""
    path = _tokens(main, ticket) / "answering.lock"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("w") as lock:
        until = time.monotonic() + ANSWER_WAIT
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > until:
                    raise TimeoutError("another answer to this ticket is being given") from None
                time.sleep(0.05)
        yield


def live_tokens(main: Path, ticket: str, verb: str) -> list[dict]:
    """The tokens for this verb that are signed, not used and under 15 minutes old. The newest comes first."""
    store, found = _tokens(main, ticket), []
    for path in store.glob("*.json"):
        token = _read(path) or {}
        about = (repo_id(main), TOKEN, ticket, verb, path.stem)
        if tuple(token.get(k) for k in ("repo", "kind", "ticket", "verb", "id")) != about:
            continue
        if 0 <= time.time_ns() - token["saved_ns"] < TOKEN_NS and not (store / f"{path.stem}.used").exists():
            found.append(token)
    return sorted(found, key=lambda token: token["saved_ns"], reverse=True)


def spend(main: Path, token: dict) -> bool:
    """Use the token up. False when another command was first. The mark stays, so a copied-back token is spent too."""
    try:
        os.close(os.open(_tokens(main, token["ticket"]) / f"{token['id']}.used", os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        return False
    return True


def unspend(main: Path, token: dict) -> None:
    """The verb was refused and changed nothing, so the owner's yes still stands."""
    (_tokens(main, token["ticket"]) / f"{token['id']}.used").unlink(missing_ok=True)
