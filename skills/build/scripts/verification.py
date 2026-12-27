"""The Verification store: what the Verifier found at one PR head, kept under the owner's home.

One JSON file per repo, ticket and PR head, with a keyed hash. The hash shows tampering. It is not the
boundary: a process that runs as the owner can read the key (ADR 0007). A record that is missing, altered
or about something else is never a pass.
"""
from __future__ import annotations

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

def save(main: Path, record: dict) -> Path:
    """Write one record, signed. A later Verification of the same head replaces it."""
    record = {**record, "repo": repo_id(main), "saved_ns": time.time_ns()}
    record["mac"] = _mac(record, stored_key() or _make_key())
    path = record_path(main, record["ticket"], record["head"])
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2, sort_keys=True))
    os.replace(tmp, path)
    return path


def load(main: Path, ticket: str, head: str) -> dict | None:
    """The record for this head, or None when there is none that can be trusted."""
    try:
        record = json.loads(record_path(main, ticket, head).read_text())
    except (OSError, ValueError):
        return None
    key = stored_key()
    if not key or not isinstance(record, dict) or not hmac.compare_digest(str(record.get("mac", "")).encode(),
                                                                          _mac(record, key).encode()):
        return None
    about = (record.get("repo"), record.get("ticket"), record.get("head"))
    return record if about == (repo_id(main), ticket, head) else None


def history(main: Path, ticket: str) -> list[dict]:
    """Every record of this ticket that can be trusted, the last one saved at the end."""
    heads = [path.stem for path in folder(main, ticket).glob("*.json")]
    found = [record for record in (load(main, ticket, head) for head in heads) if record]
    return sorted(found, key=lambda record: record.get("saved_ns", 0))


def passing(main: Path, ticket: str, head: str) -> dict | None:
    record = load(main, ticket, head)
    return record if record and record.get("result") == PASS else None
