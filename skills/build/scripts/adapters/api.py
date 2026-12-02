"""API stack adapter: HTTP backend detection, per-run port-ledgered server.

Core hooks: detect · count_tests · cleanup · register · redact (prove/checks logs)
· doctor_checks · bootstrap_worktree_copy (script-copied secrets, never Read).
"""
from __future__ import annotations

import json
import os
import re
import shlex
import signal
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from adapters.generic import count_tests  # noqa: F401  (core calls adapter.count_tests)

BASE_PORT = 8800
LOCK_TIMEOUT_S = 60
API_MARKERS = (
    "openapi.yaml", "openapi.yml", "openapi.json",
    "swagger.yaml", "swagger.yml", "swagger.json",
)
# Scrub auth material from verify logs/evidence before it hits disk.
_AUTH_PATTERNS = (
    (re.compile(r"(?i)(Authorization:\s*Bearer\s+)\S+"), r"\1***"),
    (re.compile(r"(?i)(Authorization:\s+)\S+"), r"\1***"),
    (re.compile(r"(?i)\b(Bearer\s+)[^\s'\"\\]+"), r"\1***"),
)


def api_cfg(cfg: dict) -> dict:
    return {"server": "", "redact_env": [], **cfg.get("api", {})}


def root_secret_files(main: Path, h) -> list[str]:
    """Untracked-at-root secret filenames (for worktree.copy / doctor)."""
    return sorted(
        f for f in os.listdir(main)
        if (main / f).is_file() and h.is_secret(f)
    )


def bootstrap_worktree_copy(main: Path, h) -> list[str]:
    """Wire root secrets into worktree.copy so init copies them by script (never Read)."""
    return root_secret_files(main, h)


def secret_values(r) -> list[str]:
    """Values of [api] redact_env vars — script-side only; never printed unredacted."""
    names = api_cfg(r.config).get("redact_env") or []
    if isinstance(names, str):
        names = [names]
    return [v for name in names if (v := os.environ.get(str(name), ""))]


def redact_auth(text: str, secrets: list[str] | tuple[str, ...] = ()) -> str:
    """Replace bearer/Authorization material and configured secret values with ***."""
    for pat, repl in _AUTH_PATTERNS:
        text = pat.sub(repl, text)
    for secret in secrets:
        if len(secret) >= 4 and secret in text:
            text = text.replace(secret, "***")
    return text


def redact(text: str, r=None) -> str:
    """Adapter hook: scrub auth from prove/checks command text and captured output."""
    return redact_auth(text, secret_values(r) if r is not None else ())


# ---------------------------------------------------------------- detect

def api_markers(root: Path) -> list[str]:
    """Concrete cues that suggest adapter = "api" (empty → not an HTTP-backend guess)."""
    found: list[str] = [name for name in API_MARKERS if (root / name).exists()]
    pkg = root / "package.json"
    if pkg.exists():
        try:
            blob = json.dumps(json.loads(pkg.read_text())).lower()
        except (OSError, json.JSONDecodeError):
            blob = ""
        for k in ("express", "fastify", "nestjs", "koa", "hono"):
            if k in blob:
                found.append(f"package.json:{k}")
    py = root / "pyproject.toml"
    if py.exists():
        try:
            text = py.read_text().lower()
        except OSError:
            text = ""
        for k in ("fastapi", "flask", "django", "starlette"):
            if k in text:
                found.append(f"pyproject.toml:{k}")
    return found


def detect(root: Path) -> dict:
    from adapters import generic
    found = generic.detect(root)
    if api_markers(root):
        found = {**found, "stack": "api"}
    return found


# ---------------------------------------------------------------- port ledger

def ledger_path(main: Path) -> Path:
    return main / ".harness" / "ports.ledger"


def _lock_dir(main: Path) -> Path:
    return main / ".harness" / "ports.ledger.lock"


@contextmanager
def _ledger_lock(main: Path):
    """mkdir-based exclusive lock around port-ledger reads/writes."""
    lock = _lock_dir(main)
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + LOCK_TIMEOUT_S
    while True:
        try:
            lock.mkdir()
            break
        except FileExistsError:
            if time.time() >= deadline:
                raise RuntimeError(f"timed out waiting for port ledger lock at {lock}")
            time.sleep(0.05)
    try:
        yield
    finally:
        lock.rmdir()


def _read_ledger(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        rows.append({"port": parts[0], "root": parts[1], "key": parts[2], "pid": parts[3]})
    return rows


def _write_ledger(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"{r['port']}\t{r['root']}\t{r['key']}\t{r['pid']}\n" for r in rows)
    path.write_text(body)


def _pid_alive(pid: str) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except (ValueError, ProcessLookupError, PermissionError):
        return False


def _port_listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


def claim_port(main: Path, key: str, root: Path) -> int:
    """Reserve a port for this run. Resume reclaims the same binding when present."""
    with _ledger_lock(main):
        path = ledger_path(main)
        rows = _read_ledger(path)
        root_s = str(root.resolve())
        for row in rows:
            if row["key"] == key:
                row["root"] = root_s
                _write_ledger(path, rows)
                return int(row["port"])
        used = {int(r["port"]) for r in rows}
        port = BASE_PORT
        while port in used or _port_listening(port):
            port += 1
        rows.append({"port": str(port), "root": root_s, "key": key, "pid": ""})
        _write_ledger(path, rows)
        return port


def update_ledger_pid(main: Path, key: str, pid: str) -> None:
    with _ledger_lock(main):
        path = ledger_path(main)
        rows = _read_ledger(path)
        for row in rows:
            if row["key"] == key:
                row["pid"] = pid
        _write_ledger(path, rows)


def release_port(main: Path, key: str) -> None:
    with _ledger_lock(main):
        path = ledger_path(main)
        rows = [r for r in _read_ledger(path) if r["key"] != key]
        _write_ledger(path, rows)


# ---------------------------------------------------------------- server lifecycle

def stop_server(r, release: bool = False) -> list[str]:
    s = r.state()
    pid = s.get("api_pid", "")
    lines = []
    if pid and _pid_alive(pid):
        try:
            os.killpg(int(pid), signal.SIGTERM)
        except ProcessLookupError:
            os.kill(int(pid), signal.SIGTERM)
        for _ in range(40):
            if not _pid_alive(pid):
                break
            time.sleep(0.05)
        if _pid_alive(pid):
            try:
                os.killpg(int(pid), signal.SIGKILL)
            except ProcessLookupError:
                os.kill(int(pid), signal.SIGKILL)
        lines.append(f"STOPPED api server (pid {pid})")
    if s.get("api_pid") or s.get("api_port"):
        port = s.get("api_port", "")
        r.set(api_pid="")
        update_ledger_pid(r.main, r.key, "")
        if release and port:
            release_port(r.main, r.key)
            r.set(api_port="")
            lines.append(f"RELEASED port {port}")
        elif not lines:
            lines.append("STOPPED api server")
    return lines


def cmd_server(a, h) -> int:
    r = h.Run(a.key).require()
    s = r.state()
    if a.action == "status":
        alive = bool(s.get("api_pid") and _pid_alive(s["api_pid"]))
        print(f"SERVER {'up' if alive else 'down'} port={s.get('api_port') or '-'} pid={s.get('api_pid') or '-'}")
        return 0
    if a.action == "stop":
        print("\n".join(stop_server(r)) or "SERVER not running")
        return 0

    # start
    if s.get("api_pid") and _pid_alive(s["api_pid"]) and s.get("api_port"):
        print(f"SERVER up port={s['api_port']} pid={s['api_pid']} (already running)")
        return 0

    server = api_cfg(r.config)["server"]
    if not server:
        raise h.Usage('set [api] server in .harness/config.toml, e.g. "pnpm dev --port {port}"')
    if "{port}" not in server:
        raise h.Usage("[api] server must include {port}")

    stop_server(r)  # clear a stale pid without releasing the ledger binding
    port = claim_port(r.main, r.key, r.root)
    r.set(api_port=str(port))
    cmd = h.expand(server, r)
    log_path = r.dir / "logs" / "api-server.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log = open(log_path, "a")
    log.write(f"$ {cmd}\n")
    log.flush()
    # Prefer argv form so a broken shell line fails loudly; fall back to shell for redirects.
    try:
        argv = shlex.split(cmd)
    except ValueError:
        argv = None
    if argv:
        proc = subprocess.Popen(argv, cwd=str(r.root), stdout=log, stderr=log, start_new_session=True)
    else:
        proc = subprocess.Popen(cmd, shell=True, cwd=str(r.root), stdout=log, stderr=log, start_new_session=True)
    for _ in range(50):
        if _port_listening(port):
            break
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    if not _port_listening(port):
        if proc.poll() is None:
            proc.kill()
        raise h.Fail(f"api server did not come up on port {port} → {log_path}")
    r.set(api_pid=str(proc.pid), api_port=str(port))
    update_ledger_pid(r.main, r.key, str(proc.pid))
    r.journal("decided", f"api server on port {port}")
    print(f"SERVER up port={port} pid={proc.pid}")
    return 0


def cleanup(r, h) -> list[str]:
    return stop_server(r, release=True)


def doctor_checks(main: Path, cfg: dict, h) -> list:
    def server_cmd():
        server = api_cfg(cfg)["server"]
        if not server:
            return "set [api] server with a {port} placeholder"
        if "{port}" not in server:
            return "[api] server must include {port}"
        return ""

    def secrets_copy():
        # Secrets stay out of model context: list them on worktree.copy so init copies by script.
        listed = list(cfg.get("worktree", {}).get("copy", []))
        missing = [f for f in root_secret_files(main, h) if f not in listed]
        if missing:
            return f"add to worktree.copy (script-copied, never Read): {', '.join(missing)}"
        return ""

    return [("api server command", server_cmd), ("api secrets copy", secrets_copy)]


def register(sub, h) -> None:
    def bind(fn):
        return lambda a: fn(a, h)

    api_p = sub.add_parser("api", help="API adapter: per-run port-ledgered dev server")
    asub = api_p.add_subparsers(dest="api_cmd", required=True)

    s = asub.add_parser("server", help="start/stop/status the run's ledger-assigned dev server")
    s.add_argument("action", choices=["start", "stop", "status"])
    s.add_argument("key")
    s.set_defaults(fn=bind(cmd_server))
