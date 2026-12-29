"""API stack adapter: HTTP backend detection, per-run port-ledgered server.

Core hooks: detect · count_tests · cleanup · register · redact (prove/checks logs)
· doctor_checks · bootstrap_worktree_copy (script-copied secrets, never Read)
· contract-diff (OpenAPI vs base / generated)
· GATES (done gates: OpenAPI contract diff required on the final build; declared breaks)
· server shutdown/gc (SessionEnd multi-server GC)
· server+inspector port pairs (`.harness-port` marker)
· local DB migrate (`[api] migrate` before boot)
· e2e DB seed (`[api] seed` via `harness api seed`; not on server start)
· e2e coverage-map select + generate unmapped (`harness api coverage-map`)
· e2e vitest runner (`harness api e2e`: select → ensure-dev → seed → vitest)
· live upstream-probe (`harness api probe`: §8.4 calls with redacted auth;
  optional `--schema` JSON body validation; optional `--negatives` auth/validation
  companions gated by the diff)
· secrets-cmp warn (worktree vs main; never auto-resync)
· health wait after boot (GET [api] health, else [api] openapi)
· boot log at worktree `.harness-dev.log` (cleared on stop / SessionEnd shutdown / cleanup)
"""
from __future__ import annotations

import fcntl
import filecmp
import fnmatch
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import tempfile
import time
import urllib.parse
from contextlib import contextmanager
from pathlib import Path

import core
import flaky
from adapters import generic
from adapters.protocol import Adapter, Gate, GuardRules, Slot
from adapters.selectors import selected_tests as _selected_tests
from secret_text import redact_auth, root_secret_files, secret_patterns
from shell_words import LOCAL_URL, basename

# The suite gives each test file a range of its own, so two files at once never take each other's port.
BASE_PORT = int(os.environ.get("HARNESS_API_BASE_PORT") or 8800)
BASE_INSPECTOR = int(os.environ.get("HARNESS_API_BASE_INSPECTOR") or 9300)
LOCK_TIMEOUT_S = 60
HEALTH_TIMEOUT_S = 8
HTTP_OPS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
# JSON only in this slice — YAML needs a parser dep the plugin does not carry.
OPENAPI_REPO_FILES = ("openapi.json", "swagger.json")
API_MARKERS = (
    "openapi.yaml", "openapi.yml", "openapi.json",
    "swagger.yaml", "swagger.yml", "swagger.json",
)
_FLAKE_PASS_RE = re.compile(r"\(retry\s*x?\d+\)", re.I)


def api_cfg(cfg: dict) -> dict:
    return {
        "server": "",
        "migrate": "",
        "seed": "",
        "coverage_map": "e2e/coverage-map.yaml",
        "e2e": "vitest",
        "e2e_config": "e2e/vitest.config.ts",
        "redact_env": [],
        "health": "",
        "openapi": "/openapi.json",
        "contract_base": "",
        **cfg.get("api", {}),
    }


def bootstrap_worktree_copy(main: Path) -> list[str]:
    """Wire root secrets into worktree.copy so init copies them by script (never Read)."""
    return root_secret_files(main)


def _base_rev(main: Path) -> str:
    repo = core.load_config(main).get("repo", {})
    remote, base = repo.get("remote", "origin"), repo.get("base", "main")
    for rev in (f"{remote}/{base}", base, "HEAD"):
        if core.git_run(main, "rev-parse", "--verify", "--quiet", rev).returncode == 0:
            return rev
    return "HEAD"


def missing_committed_ignore(main: Path, names: list[str]) -> list[str]:
    """Root secrets the base commit's .gitignore would not ignore.

    info/exclude is local and is not enough: a worktree is created from the base commit.
    """
    if not names:
        return []
    rev = _base_rev(main)
    show = core.git_run(main, "show", f"{rev}:.gitignore")
    gitignore = show.stdout if show.returncode == 0 else ""
    missing = []
    with tempfile.TemporaryDirectory() as d:
        core.git_run(d, "init", "-q", check=True)
        (Path(d) / ".gitignore").write_text(gitignore)
        for name in names:
            if core.git_run(d, "check-ignore", "-q", "--", name).returncode != 0:
                missing.append(name)
    return missing


def seal_secret_excludes(main: Path) -> None:
    """Keep root secrets un-addable in every worktree. Not a substitute for a committed .gitignore."""
    names = root_secret_files(main)
    if not names:
        return
    exclude = Path(core.git(main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    exclude.parent.mkdir(parents=True, exist_ok=True)
    lines = exclude.read_text().splitlines() if exclude.exists() else []
    added = []
    for name in names:
        entry = f"/{name}"
        if entry not in lines and name not in lines:
            lines.append(entry)
            added.append(entry)
    if not added:
        return
    exclude.write_text("\n".join(lines) + "\n")
    print(f"EXCLUDED secret file(s) via .git/info/exclude: {', '.join(added)}")


def secret_values(r) -> list[str]:
    """Values of [api] redact_env vars — script-side only; never printed unredacted."""
    names = api_cfg(r.config).get("redact_env") or []
    if isinstance(names, str):
        names = [names]
    return [v for name in names if (v := os.environ.get(str(name), ""))]


def redact(text: str, r=None) -> str:
    """Adapter hook: scrub auth from prove/checks command text and captured output."""
    return redact_auth(text, secret_values(r) if r is not None else ())


# ---------------------------------------------------------------- detect

def api_markers(root: Path, files: list[str] | tuple[str, ...] = ()) -> list[str]:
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


# What `build --investigate` most often needs to read from production (harness-init offers it).
PROBE_SUGGESTION = {"logs": "scripts/probe-logs.sh {query}"}


def detect(root: Path) -> dict:
    found = generic.detect(root)
    if api_markers(root):
        found = {**found, "stack": "api"}
    return found


# ---------------------------------------------------------------- port ledger

def selected_tests(words: list[str]) -> tuple | None:
    """Core hook. `harness api probe` is its call: `--save` only names the file the call is kept in."""
    for i in range(len(words) - 1):
        if words[i:i + 2] == ["api", "probe"] and i and Path(words[i - 1]).name in ("harness", "harness.py"):
            kept, rest = [], iter(words[i + 2:])
            for word in rest:
                if word == "--save":
                    next(rest, None)
                elif not word.startswith("--save="):
                    kept.append(word)
            return ("api probe", *kept)
    return _selected_tests(words)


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
    """Parse ledger rows.

    Current: port \\t inspector \\t root \\t key \\t pid \\t session
    Legacy (pre-inspector): port \\t root \\t key \\t pid [\\t session]
    """
    if not path.exists():
        return []
    rows = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        if len(parts) >= 6:
            rows.append({
                "port": parts[0],
                "inspector": parts[1],
                "root": parts[2],
                "key": parts[3],
                "pid": parts[4],
                "session": parts[5],
            })
        else:
            # 4- or 5-column legacy rows have no inspector column.
            rows.append({
                "port": parts[0],
                "inspector": "",
                "root": parts[1],
                "key": parts[2],
                "pid": parts[3],
                "session": parts[4] if len(parts) > 4 else "",
            })
    return rows


def _write_ledger(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(
        f"{r['port']}\t{r.get('inspector', '')}\t{r['root']}\t{r['key']}\t"
        f"{r['pid']}\t{r.get('session', '')}\n"
        for r in rows
    )
    path.write_text(body)


def _next_free_port(start: int, used: set[int]) -> int:
    port = start
    while port in used or _port_listening(port):
        port += 1
    return port


def _harness_port_path(root: Path) -> Path:
    return Path(root) / ".harness-port"


def write_harness_port(root: Path, port: str | int, inspector: str | int, pid: str | int) -> None:
    _harness_port_path(root).write_text(f"{port} {inspector} {pid}\n")


def clear_harness_port(root: Path) -> None:
    path = _harness_port_path(root)
    if path.exists():
        path.unlink()


def clear_harness_dev_log(root: Path) -> None:
    """Remove worktree `.harness-dev.log` on stop (missing → silent no-op)."""
    path = Path(root) / ".harness-dev.log"
    if path.exists():
        path.unlink()


def _pid_alive(pid: str) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except (ValueError, ProcessLookupError, PermissionError):
        return False


def openapi_path(cfg: dict) -> str:
    path = api_cfg(cfg).get("openapi") or "/openapi.json"
    return path if str(path).startswith("/") else f"/{path}"


def ready_path(cfg: dict) -> str:
    """The path that says the server is ready. `[api] health` says nothing about a contract."""
    path = str(api_cfg(cfg).get("health") or "").strip()
    return "/" + path.removeprefix("/") if path else openapi_path(cfg)


def openapi_url(port: int | str, path: str) -> str:
    return f"http://127.0.0.1:{port}{path if str(path).startswith('/') else '/' + path}"


def bearer_headers(r) -> dict[str, str]:
    """Accept + optional Bearer from the first set [api] redact_env value (script-side)."""
    headers = {"Accept": "application/json"}
    for name in api_cfg(r.config).get("redact_env") or []:
        val = os.environ.get(str(name), "")
        if val:
            headers["Authorization"] = f"Bearer {val}"
            break
    return headers


def probe_ready(port: int | str, path: str, headers: dict[str, str] | None = None) -> bool:
    """True when GET path returns 2xx (readiness only — not a schema parse)."""
    import http.client  # here, because the guard loads this module on every call and never reaches a server
    import urllib.error
    import urllib.request
    req = urllib.request.Request(
        openapi_url(port, path),
        headers=headers or {"Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            status = getattr(resp, "status", 200)
            return 200 <= int(status) < 300
    except urllib.error.HTTPError as e:
        try:
            e.close()
        except Exception:
            pass
        return False
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError):  # the last two: no valid path
        return False


def wait_ready(r, port: int | str, *, proc=None, timeout_s: float = HEALTH_TIMEOUT_S) -> None:
    """Poll GET ready_path until 2xx or timeout. Raises h.Fail on failure."""
    path = ready_path(r.config)
    headers = bearer_headers(r)
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if probe_ready(port, path, headers):
            return
        if proc is not None and proc.poll() is not None:
            break
        time.sleep(0.1)
    raise core.Fail(f"api health check failed on {openapi_url(port, path)} (`[api] health` sets the path)")


def _port_listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


@contextmanager
def _booting(port: int):
    """Hold this port on this machine while a server boots on it.

    Every repo has its own ledger. Without this, two of them can boot on one port at once, and the one that
    loses sees the winner answer and takes that server for its own. The folder is not `$TMPDIR`: an agent
    session often has one of its own, and then nothing would be shared.
    """
    folder = Path("/tmp") / f"harness-ports-{os.getuid()}"
    try:
        folder.mkdir(mode=0o700, exist_ok=True)
        lock = (folder / str(port)).open("w")
    except OSError as e:  # a sandbox without /tmp: boot unguarded, as before
        print(f"WARN no port lock ({e}): another repo that starts a server right now could get the same port")
        yield
        return
    with lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def owner_session(explicit: str = "") -> str:
    """Session that owns a started server. Subagents should inherit the parent id via env."""
    return (
        (explicit or "").strip()
        or os.environ.get("HARNESS_API_SESSION", "").strip()
        or os.environ.get("CLAUDE_SESSION_ID", "").strip()
    )


def claim_port(main: Path, key: str, root: Path, session: str = "") -> tuple[int, int]:
    """Reserve a server+inspector port pair. Resume reclaims the same pair when present.

    Legacy rows without an inspector gain one on the next claim.
    """
    with _ledger_lock(main):
        path = ledger_path(main)
        rows = _read_ledger(path)
        root_s = str(root.resolve())

        def _used() -> set[int]:
            used: set[int] = set()
            for r in rows:
                used.add(int(r["port"]))
                if r.get("inspector"):
                    used.add(int(r["inspector"]))
            return used

        for row in rows:
            if row["key"] == key:
                row["root"] = root_s
                if session:
                    row["session"] = session
                if not row.get("inspector"):
                    row["inspector"] = str(_next_free_port(BASE_INSPECTOR, _used()))
                _write_ledger(path, rows)
                return int(row["port"]), int(row["inspector"])
        used = _used()
        port = _next_free_port(BASE_PORT, used)
        used.add(port)
        inspector = _next_free_port(BASE_INSPECTOR, used)
        rows.append({
            "port": str(port),
            "inspector": str(inspector),
            "root": root_s,
            "key": key,
            "pid": "",
            "session": session,
        })
        _write_ledger(path, rows)
        return port, inspector


def update_ledger_pid(main: Path, key: str, pid: str, session: str | None = None) -> None:
    with _ledger_lock(main):
        path = ledger_path(main)
        rows = _read_ledger(path)
        for row in rows:
            if row["key"] == key:
                row["pid"] = pid
                # Only set when non-empty so a start without env cannot wipe a prior owner.
                if session:
                    row["session"] = session
        _write_ledger(path, rows)


def release_port(main: Path, key: str) -> None:
    with _ledger_lock(main):
        path = ledger_path(main)
        rows = [r for r in _read_ledger(path) if r["key"] != key]
        _write_ledger(path, rows)


# ---------------------------------------------------------------- secrets-cmp (warn only)

def secrets_drift_warnings(r) -> list[str]:
    """Compare script-copied secrets in the worktree against main.

    Mirrors staged ensure-dev `cmp -s`: WARN on drift or a missing side, never
    print values, never auto-resync. Non-secret entries on worktree.copy are
    skipped. Empty copy list is a no-op.
    """
    names = list(r.config.get("worktree", {}).get("copy", []) or [])
    if not names:
        return []
    extra = secret_patterns(r.main)
    lines: list[str] = []
    for name in names:
        rel = str(name).strip()
        if not rel or not core.is_secret(rel, extra):
            continue
        main_path = r.main / rel
        wt_path = r.root / rel
        try:
            main_ok = main_path.is_file()
            wt_ok = wt_path.is_file()
            if not main_ok and not wt_ok:
                continue
            same = main_ok and wt_ok and filecmp.cmp(main_path, wt_path, shallow=False)
        except OSError:
            same = False
        if not same:
            lines.append(f"WARN secrets differ from main: {rel} (not auto-synced)")
    return lines


# ---------------------------------------------------------------- local DB migrate

def run_migrate(r) -> list[str]:
    """Run `[api] migrate` in the worktree. Empty/missing is a no-op.

    Callers claim the port pair first so `{port}` / `{inspector}` can expand.
    Local only — never a remote migrate/deploy.
    """
    migrate = (api_cfg(r.config).get("migrate") or "").strip()
    if not migrate:
        return []
    cmd = core.expand(migrate, r)
    log_path = r.dir / "logs" / "api-migrate.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    # Prefer argv form so a broken shell line fails loudly; fall back to shell for redirects.
    try:
        argv = shlex.split(cmd)
    except ValueError:
        argv = None
    if argv:
        proc = subprocess.run(argv, cwd=str(r.root), capture_output=True, text=True)
    else:
        proc = subprocess.run(cmd, shell=True, cwd=str(r.root), capture_output=True, text=True)
    blob = f"$ {cmd}\n{proc.stdout}{proc.stderr}"
    log_path.write_text(redact(blob, r))
    if proc.returncode != 0:
        raise core.Fail(
            f"api migrate exited {proc.returncode} → {log_path}"
        )
    return [f"MIGRATED → {log_path}"]


def ensure_ports_for_expand(r, session: str = "") -> tuple[int, int]:
    """Claim (or reclaim) the run's port pair so `{port}` / `{inspector}` expand."""
    port, inspector = claim_port(r.main, r.key, r.root, session=session)
    r.set(api_port=str(port), api_inspector=str(inspector))
    return port, inspector


def cmd_migrate(a) -> int:
    r = core.Run(a.key).require()
    if not (api_cfg(r.config).get("migrate") or "").strip():
        print("MIGRATE skipped (no [api] migrate)")
        return 0
    session = owner_session(getattr(a, "session", "") or "")
    ensure_ports_for_expand(r, session=session)
    lines = run_migrate(r)
    print("\n".join(lines) or "MIGRATE ok")
    return 0


# ---------------------------------------------------------------- e2e DB seed (not on server start)

def run_seed(r) -> list[str]:
    """Run `[api] seed` in the worktree. Empty/missing is a no-op.

    Callers claim the port pair first so `{port}` / `{inspector}` can expand.
    Local fixture seed only — never a remote seed/deploy. Not invoked from
    `server start` (deep-dive §8.3 e2e path after ensure-dev).
    """
    seed = (api_cfg(r.config).get("seed") or "").strip()
    if not seed:
        return []
    cmd = core.expand(seed, r)
    log_path = r.dir / "logs" / "api-seed.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    # Prefer argv form so a broken shell line fails loudly; fall back to shell for redirects.
    try:
        argv = shlex.split(cmd)
    except ValueError:
        argv = None
    if argv:
        proc = subprocess.run(argv, cwd=str(r.root), capture_output=True, text=True)
    else:
        proc = subprocess.run(cmd, shell=True, cwd=str(r.root), capture_output=True, text=True)
    blob = f"$ {cmd}\n{proc.stdout}{proc.stderr}"
    log_path.write_text(redact(blob, r))
    if proc.returncode != 0:
        raise core.Fail(
            f"api seed exited {proc.returncode} → {log_path}"
        )
    return [f"SEEDED → {log_path}"]


def cmd_seed(a) -> int:
    r = core.Run(a.key).require()
    if not (api_cfg(r.config).get("seed") or "").strip():
        print("SEED skipped (no [api] seed)")
        return 0
    session = owner_session(getattr(a, "session", "") or "")
    ensure_ports_for_expand(r, session=session)
    lines = run_seed(r)
    print("\n".join(lines) or "SEED ok")
    return 0


# ---------------------------------------------------------------- e2e coverage-map (select + generate)

def _parse_flow_list(raw: str) -> list[str]:
    """Parse a `[a, b]` or `[a]` YAML flow list into strings."""
    inner = raw.strip()
    if inner.startswith("[") and inner.endswith("]"):
        inner = inner[1:-1]
    if not inner.strip():
        return []
    out: list[str] = []
    for part in inner.split(","):
        item = part.strip().strip("'\"").strip()
        if item:
            out.append(item)
    return out


def load_coverage_map(text: str) -> list[dict]:
    """Load the deep-dive coverage-map schema (stdlib only — no PyYAML).

    Expected shape::

        areas:
          - tags: [smoke]
            match: [src/index.ts]
          - tags: [scan]
            upstream: true
            match: [src/clients/ScanClient*]
    """
    areas: list[dict] = []
    current: dict | None = None
    in_areas = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.strip()
        if stripped == "areas:":
            in_areas = True
            continue
        if not in_areas:
            continue
        if stripped.startswith("- "):
            if current is not None:
                areas.append(current)
            current = {"tags": [], "match": [], "upstream": False}
            rest = stripped[2:].strip()
            if rest:
                # Inline first field on the dash line: `- tags: [smoke]`
                if rest.startswith("tags:"):
                    current["tags"] = _parse_flow_list(rest.split(":", 1)[1])
                elif rest.startswith("match:"):
                    current["match"] = _parse_flow_list(rest.split(":", 1)[1])
                elif rest.startswith("upstream:"):
                    current["upstream"] = rest.split(":", 1)[1].strip().lower() in (
                        "true", "yes", "1",
                    )
            continue
        if current is None:
            continue
        if stripped.startswith("tags:"):
            current["tags"] = _parse_flow_list(stripped.split(":", 1)[1])
        elif stripped.startswith("match:"):
            current["match"] = _parse_flow_list(stripped.split(":", 1)[1])
        elif stripped.startswith("upstream:"):
            current["upstream"] = stripped.split(":", 1)[1].strip().lower() in (
                "true", "yes", "1",
            )
    if current is not None:
        areas.append(current)
    return areas


def dump_coverage_map(areas: list[dict]) -> str:
    """Serialize areas back to the documented YAML subset."""
    lines = ["areas:"]
    for area in areas:
        tags = ", ".join(area.get("tags") or [])
        match = ", ".join(area.get("match") or [])
        lines.append(f"  - tags: [{tags}]")
        if area.get("upstream"):
            lines.append("    upstream: true")
        lines.append(f"    match: [{match}]")
    return "\n".join(lines) + "\n"


def _path_matches(path: str, pattern: str) -> bool:
    """Match a repo-relative path against a coverage-map glob (`*` / `**`)."""
    path = path.replace("\\", "/")
    pattern = pattern.replace("\\", "/")
    if pattern.endswith("/**"):
        root = pattern[:-3]
        return path == root or path.startswith(root + "/")
    if "**" in pattern:
        # Convert ** to * for fnmatch (plugin stays stdlib-only).
        pattern = pattern.replace("**", "*")
    return fnmatch.fnmatch(path, pattern)


def _is_coverage_candidate(path: str) -> bool:
    """src/ and migration paths are the deep-dive unmapped candidates."""
    norm = path.replace("\\", "/")
    lower = norm.lower()
    if norm.startswith("src/") or "/src/" in f"/{norm}":
        return True
    if "migration" in lower:
        return True
    return False


def _pattern_prefix_score(path: str, pattern: str) -> int:
    """How many leading path segments path shares with pattern (globs stripped)."""
    path_parts = path.replace("\\", "/").split("/")
    stem = pattern.replace("\\", "/").rstrip("*").rstrip("/")
    stem_parts = [p for p in stem.split("/") if p and p != "**"]
    score = 0
    for a, b in zip(path_parts, stem_parts):
        if a == b or ("*" in b and fnmatch.fnmatch(a, b)):
            score += 1
        else:
            break
    return score


def select_coverage_tags(
    areas: list[dict],
    paths: list[str],
    *,
    include_upstream: bool = False,
) -> tuple[list[str], list[str]]:
    """Return (sorted tags, unmapped candidate paths). `smoke` is always included.

    Upstream areas always count for mapped-vs-unmapped. Their tags are included
    only when ``include_upstream`` is true.
    """
    tags: set[str] = {"smoke"}
    matched: set[str] = set()
    for path in paths:
        norm = path.replace("\\", "/")
        for area in areas:
            if not any(_path_matches(norm, pat) for pat in (area.get("match") or [])):
                continue
            matched.add(norm)
            if area.get("upstream") and not include_upstream:
                continue
            tags.update(area.get("tags") or [])
    unmapped = sorted(
        {
            p.replace("\\", "/")
            for p in paths
            if _is_coverage_candidate(p) and p.replace("\\", "/") not in matched
        }
    )
    return sorted(tags), unmapped


def nearest_coverage_area(areas: list[dict], path: str) -> dict | None:
    """Pick the area whose match patterns share the longest path prefix with path."""
    norm = path.replace("\\", "/")
    best: dict | None = None
    best_score = -1
    for area in areas:
        if area.get("upstream"):
            continue
        patterns = area.get("match") or []
        if not patterns:
            score = 0
        else:
            score = max(_pattern_prefix_score(norm, pat) for pat in patterns)
        if score > best_score:
            best_score = score
            best = area
    if best is None and areas:
        # Fall back to first non-upstream area, else first area.
        for area in areas:
            if not area.get("upstream"):
                return area
        return areas[0]
    return best


def generate_coverage_unmapped(areas: list[dict], unmapped: list[str]) -> list[str]:
    """Append each unmapped path to the nearest area's match list. Returns GENERATED lines."""
    lines: list[str] = []
    for path in unmapped:
        area = nearest_coverage_area(areas, path)
        if area is None:
            area = {"tags": ["smoke"], "match": [], "upstream": False}
            areas.append(area)
        matches = area.setdefault("match", [])
        if path not in matches:
            matches.append(path)
        tag_note = ",".join(area.get("tags") or []) or "(no-tags)"
        lines.append(f"GENERATED {path} → area tags=[{tag_note}]")
    return lines


def git_changed_paths(root: Path, since: str) -> list[str]:
    """Repo-relative paths changed since `since` (ACMR only)."""
    proc = core.git_run(root, "diff", "--name-only", "--diff-filter=ACMR", since)
    if proc.returncode != 0:
        raise core.Fail(
            f"git diff --name-only {since} failed: {(proc.stderr or proc.stdout).strip()}"
        )
    return [line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()]


def cmd_coverage_map(a) -> int:
    r = core.Run(a.key).require()
    rel = (api_cfg(r.config).get("coverage_map") or "e2e/coverage-map.yaml").strip()
    map_path = r.root / rel
    paths: list[str] = list(getattr(a, "path", None) or [])
    changed_since = getattr(a, "changed_since", None)
    if changed_since is None and not paths:
        changed_since = _default_base_ref(r)
    if changed_since:
        paths = sorted(set(paths) | set(git_changed_paths(r.root, changed_since)))
    include_upstream = bool(getattr(a, "include_upstream", False))
    do_generate = bool(getattr(a, "generate", False))

    map_exists = map_path.is_file()
    areas = load_coverage_map(map_path.read_text()) if map_exists else []
    if map_exists:
        tags, unmapped = select_coverage_tags(
            areas, paths, include_upstream=include_upstream,
        )
    else:
        candidates = sorted(
            {p.replace("\\", "/") for p in paths if _is_coverage_candidate(p)}
        )
        if not do_generate or not candidates:
            print(f"COVERAGE-MAP skipped (no map at {rel})")
            return 0
        unmapped = candidates
        tags = ["smoke"]

    gen_lines: list[str] = []
    if do_generate and unmapped:
        gen_lines = generate_coverage_unmapped(areas, unmapped)
        map_path.parent.mkdir(parents=True, exist_ok=True)
        map_path.write_text(dump_coverage_map(areas))
        tags, unmapped = select_coverage_tags(
            areas, paths, include_upstream=include_upstream,
        )

    lines = [f"TAGS {' '.join(tags)}"]
    if unmapped:
        lines.append("UNMAPPED " + " ".join(unmapped))
    lines.extend(gen_lines)
    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------- e2e vitest runner (deep-dive §8.3)

def e2e_config_rel(cfg: dict) -> str:
    return (api_cfg(cfg).get("e2e_config") or "e2e/vitest.config.ts").strip()


def e2e_tag_regex(tags: list[str]) -> str:
    """Vitest `-t` filter matching describe titles that carry any selected `[tag]`."""
    parts = [re.escape(t) for t in tags if t]
    if not parts:
        parts = ["smoke"]
    return r"\[(" + "|".join(parts) + r")\]"


def detect_flake_pass(output: str) -> bool:
    """True when vitest reports a pass that only succeeded after --retry."""
    return bool(_FLAKE_PASS_RE.search(output or ""))


def resolve_e2e_paths(r, a) -> list[str]:
    """Union of --path and --changed-since paths (same defaults as coverage-map)."""
    paths: list[str] = list(getattr(a, "path", None) or [])
    changed_since = getattr(a, "changed_since", None)
    if changed_since is None and not paths:
        changed_since = _default_base_ref(r)
    if changed_since:
        paths = sorted(set(paths) | set(git_changed_paths(r.root, changed_since)))
    return paths


def select_e2e_tags_for_run(r, a) -> list[str]:
    """Tags for this e2e run: coverage-map selection + optional --include-tags."""
    rel = (api_cfg(r.config).get("coverage_map") or "e2e/coverage-map.yaml").strip()
    map_path = r.root / rel
    paths = resolve_e2e_paths(r, a)
    include_upstream = bool(getattr(a, "include_upstream", False))
    extra = [t for t in (getattr(a, "include_tags", None) or []) if t]
    if map_path.is_file():
        areas = load_coverage_map(map_path.read_text())
        tags, _unmapped = select_coverage_tags(
            areas, paths, include_upstream=include_upstream,
        )
    else:
        tags = ["smoke"]
    return sorted(set(tags) | set(extra))


def build_vitest_argv(
    r,
    *,
    tags: list[str],
    output_dir: Path,
    spec: str | None = None,
) -> list[str]:
    """Build `vitest run …` argv (prefix from [api] e2e)."""
    runner = (api_cfg(r.config).get("e2e") or "vitest").strip() or "vitest"
    try:
        prefix = shlex.split(runner)
    except ValueError as e:
        raise core.Usage(f"bad [api] e2e command: {e}") from e
    if not prefix:
        raise core.Usage("[api] e2e must name a vitest binary")
    config = e2e_config_rel(r.config)
    junit = output_dir / "junit.xml"
    argv = [
        *prefix,
        "run",
        "--config", config,
        "--retry=1",
        "--reporter=default",
        "--reporter=junit",
        "--outputFile", str(junit),
        "-t", e2e_tag_regex(tags),
    ]
    if spec:
        argv.append(spec)
    return argv


def run_e2e_vitest(r, *, tags: list[str], spec: str | None = None,
                   output_dir: Path | None = None) -> list[str]:
    """Run vitest for selected tags. Writes junit + redacted api-e2e.log."""
    out_dir = output_dir or (r.dir / "verify" / "e2e")
    out_dir.mkdir(parents=True, exist_ok=True)
    argv = build_vitest_argv(r, tags=tags, output_dir=out_dir, spec=spec)
    port = r.state().api_port.strip()
    if not port:
        raise core.Fail("api e2e needs api_port after server start")
    env = os.environ.copy()
    env["BASE_URL"] = f"http://127.0.0.1:{port}"
    log_path = r.dir / "logs" / "api-e2e.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd_display = " ".join(shlex.quote(a) for a in argv)
    build = r.build_fingerprint()
    selected = " ".join([*tags, spec or ""])
    try:
        proc = subprocess.run(argv, cwd=str(r.root), capture_output=True, text=True, env=env)
    except FileNotFoundError as e:
        raise core.Fail(f"api e2e runner not found: {argv[0]}") from e
    blob = f"$ {cmd_display}\n{proc.stdout}{proc.stderr}"
    log_path.write_text(redact(blob, r))
    lines = [f"E2E tags={' '.join(tags)} → {log_path}"]
    if detect_flake_pass(proc.stdout + proc.stderr):
        lines.append("FLAKE-PASS")
        if proc.returncode == 0:
            retried = flaky.retry_passes(redact(proc.stdout + proc.stderr, r))
            if retried:
                flaky.record(r, "api e2e", retried, build, core.now())
            else:
                flaky.record_nameless(r, "api e2e", selected, build, core.now())
    # Selected tags grow with the diff. A run of more tags, with no spec, covers a run of fewer.
    flaky.observe(r, "api e2e", selected, proc.returncode == 0,
                  redact(proc.stdout + proc.stderr, r), build, r.tree_id(), core.now(),
                  covers=None if spec else lambda entry: (
                      entry["where"] == "api e2e" and set(entry["cmd"].split()) <= {*tags}))
    if proc.returncode != 0:
        raise core.Fail(f"api e2e exited {proc.returncode} → {log_path}")
    lines.append(f"E2E ok junit={out_dir / 'junit.xml'}")
    return lines


def _emit(lines: list[str], *more: str) -> None:
    """Print step lines immediately so failures still show prior progress."""
    for line in more:
        if line:
            print(line)
            lines.append(line)


def cmd_e2e(a) -> int:
    """§8.3 path: select tags → ensure-dev → seed → vitest (refuse --remote)."""
    if getattr(a, "remote", False):
        raise core.Usage("api e2e refuses --remote (local worktree server only)")
    r = core.Run(a.key).require()
    cfg_rel = e2e_config_rel(r.config)
    if not (r.root / cfg_rel).is_file():
        print(f"E2E skipped (no config at {cfg_rel})")
        return 0

    tags = select_e2e_tags_for_run(r, a)
    session = owner_session(getattr(a, "session", "") or "")
    lines: list[str] = []
    _emit(lines, f"TAGS {' '.join(tags)}")
    # start_server prints its own lines immediately (visible on later Fail).
    lines.extend(start_server(r, session=session))
    for line in run_seed(r):
        _emit(lines, line)
    spec = (getattr(a, "spec", None) or "").strip() or None
    out = getattr(a, "output_dir", None) or ""
    output_dir = Path(out) if out else (r.dir / "verify" / "e2e")
    for line in run_e2e_vitest(r, tags=tags, spec=spec, output_dir=output_dir):
        _emit(lines, line)
    return 0


# ---------------------------------------------------------------- server lifecycle

def _kill_pid(pid: str) -> bool:
    """SIGTERM then SIGKILL a process group. Returns True if a signal was sent.

    On macOS, signalling a process group whose only member has exited but not
    been reaped raises PermissionError (not ProcessLookupError). Treat that the
    same as "already stopped".
    """
    if not pid or not _pid_alive(pid):
        return False
    try:
        os.killpg(int(pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        try:
            os.kill(int(pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return False
    for _ in range(40):
        if not _pid_alive(pid):
            return True
        time.sleep(0.05)
    if _pid_alive(pid):
        try:
            os.killpg(int(pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            try:
                os.kill(int(pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    return True


def stop_server(r, release: bool = False) -> list[str]:
    s = r.state()
    pid = s.api_pid
    lines = []
    if _kill_pid(pid):
        lines.append(f"STOPPED api server (pid {pid})")
    if s.api_pid or s.api_port or s.api_inspector:
        port = s.api_port
        inspector = s.api_inspector
        r.set(api_pid="")
        update_ledger_pid(r.main, r.key, "")
        root = s.worktree
        if root:
            clear_harness_port(Path(root))
            clear_harness_dev_log(Path(root))
        if release and port:
            release_port(r.main, r.key)
            r.set(api_port="", api_inspector="")
            detail = f"port {port}" + (f" inspector {inspector}" if inspector else "")
            lines.append(f"RELEASED {detail}")
        elif not lines:
            lines.append("STOPPED api server")
    return lines


def _clear_run_pid(key: str) -> None:
    """Clear api_pid on the run state when present; ignore missing runs."""
    try:
        r = core.Run(key).require()
    except core.Usage:
        return
    if r.state().api_pid:
        r.set(api_pid="")


def shutdown_session(main: Path, session: str) -> list[str]:
    """Stop every server owned by this session; keep port bindings for resume.

    Rows with an empty session (legacy ledger or start without env) are not
    attributed to this SessionEnd — stop them with `server stop <T>` or cleanup.
    """
    if not session:
        raise core.Usage(
            "shutdown needs a session id: set HARNESS_API_SESSION / CLAUDE_SESSION_ID "
            "or pass --session"
        )
    # Snapshot under the lock, kill outside it so other runs can still claim ports.
    with _ledger_lock(main):
        path = ledger_path(main)
        rows = _read_ledger(path)
        targets = [dict(r) for r in rows if r.get("session") == session]
        unowned_live = sum(
            1 for r in rows
            if not r.get("session") and r.get("pid") and _pid_alive(r["pid"])
        )
    lines = []
    for row in targets:
        pid = row.get("pid", "")
        if _kill_pid(pid):
            lines.append(f"SHUTDOWN {row['key']} pid={pid} port={row['port']}")
        elif pid:
            lines.append(f"SHUTDOWN {row['key']} already down port={row['port']}")
        else:
            lines.append(f"SHUTDOWN {row['key']} idle port={row['port']}")
        clear_harness_port(Path(row["root"]))
        clear_harness_dev_log(Path(row["root"]))
        _clear_run_pid(row["key"])
    with _ledger_lock(main):
        path = ledger_path(main)
        rows = _read_ledger(path)
        keys = {t["key"] for t in targets}
        for row in rows:
            if row["key"] in keys:
                row["pid"] = ""
        _write_ledger(path, rows)
    if unowned_live:
        lines.append(
            f"WARN {unowned_live} server(s) have no owner session — "
            "SessionEnd left them up; use `api server stop <T>` or cleanup"
        )
    return lines


def gc_ledger(main: Path) -> list[str]:
    """Reap ledger rows whose worktree root is gone; stop orphaned pids."""
    with _ledger_lock(main):
        path = ledger_path(main)
        rows = _read_ledger(path)
        gone = [dict(r) for r in rows if not Path(r["root"]).is_dir()]
    lines = []
    for row in gone:
        pid = row.get("pid", "")
        if _kill_pid(pid):
            lines.append(f"GC {row['key']} stopped orphan pid={pid} port={row['port']}")
        else:
            lines.append(f"GC {row['key']} reaped gone root port={row['port']}")
        clear_harness_port(Path(row["root"]))
        _clear_run_pid(row["key"])
    gone_keys = {r["key"] for r in gone}
    with _ledger_lock(main):
        path = ledger_path(main)
        rows = [r for r in _read_ledger(path) if r["key"] not in gone_keys]
        # Also drop any newly-gone roots discovered while we were killing.
        keep = []
        for r in rows:
            if Path(r["root"]).is_dir():
                keep.append(r)
            else:
                lines.append(f"GC {r['key']} reaped gone root port={r['port']}")
        _write_ledger(path, keep)
    return lines


def cmd_server(a) -> int:
    action = a.action
    if action == "shutdown":
        session = owner_session(getattr(a, "session", "") or "")
        lines = shutdown_session(core.main_root(Path.cwd()), session)
        print("\n".join(lines) or f"SHUTDOWN none for session={session}")
        return 0
    if action == "gc":
        lines = gc_ledger(core.main_root(Path.cwd()))
        print("\n".join(lines) or "GC none")
        return 0

    if not getattr(a, "key", None):
        raise core.Usage(f"api server {action} requires <T>")
    r = core.Run(a.key).require()
    s = r.state()
    if action == "status":
        alive = bool(s.api_pid and _pid_alive(s.api_pid))
        print(
            f"SERVER {'up' if alive else 'down'} port={s.api_port or '-'} "
            f"inspector={s.api_inspector or '-'} pid={s.api_pid or '-'}"
        )
        return 0
    if action == "stop":
        print("\n".join(stop_server(r)) or "SERVER not running")
        return 0

    session = owner_session(getattr(a, "session", "") or "")
    start_server(r, session=session)
    return 0


def _boot(r, server: str, port: int, may_move: bool) -> subprocess.Popen | None:
    """Boot this tree's server and wait until it is healthy. None when another process took the port first."""
    cmd = core.expand(server, r)
    # Operators look next to `.harness-port`; keep the log at the worktree root.
    log_path = Path(r.root) / ".harness-dev.log"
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
        if proc.poll() is not None:
            break
        if _port_listening(port):
            break
        time.sleep(0.1)

    def lost_port() -> bool:
        """Our server ended and the port still answers: another process has it."""
        return may_move and proc.poll() is not None and _port_listening(port)

    # Require *this* process to still be alive — another occupant of the port is not ours.
    if proc.poll() is not None or not _port_listening(port):
        if proc.poll() is None:
            _kill_pid(str(proc.pid))
        clear_harness_port(r.root)
        if lost_port():
            return None
        raise core.Fail(f"api server did not come up on port {port} → {log_path}")
    try:
        wait_ready(r, port, proc=proc)
    except core.Fail as e:
        lost = lost_port()  # it answered before our server had tried to bind it
        if proc.poll() is None:
            _kill_pid(str(proc.pid))
        clear_harness_port(r.root)
        if lost:
            return None
        raise core.Fail(f"{e} → {log_path}")
    return proc


def start_server(r, session: str = "", tries: int = 10) -> list[str]:
    """Ensure the run's localhost server is up. Prints status / warn lines as they happen.

    Each repo has its own ledger, so two of them can pick the same free port at once. They boot one after the
    other, and the second picks another port, up to `tries` of them. A port the run already had is kept: a failure
    there is reported.

    Printing immediately keeps migrate / secrets-cmp visible if a later Fail aborts boot.
    """
    lines: list[str] = []

    def note(line: str) -> None:
        lines.append(line)
        print(line)

    s = r.state()
    if s.api_pid and _pid_alive(s.api_pid) and s.api_port:
        # Refresh session ownership when the same process is reused mid-session.
        # Also upgrade a pre-inspector binding so .harness-port never lacks the pair.
        # Only reuse when the health path still answers — otherwise fall through and restart.
        port, inspector = claim_port(r.main, r.key, r.root, session=session)
        r.set(api_port=str(port), api_inspector=str(inspector))
        if probe_ready(port, ready_path(r.config), bearer_headers(r)):
            if session:
                update_ledger_pid(r.main, r.key, s.api_pid, session=session)
            write_harness_port(r.root, port, inspector, s.api_pid)
            note(
                f"SERVER up port={port} inspector={inspector} "
                f"pid={s.api_pid} (already running)"
            )
            return lines

    server = api_cfg(r.config)["server"]
    if not server:
        raise core.Usage(
            'set [api] server in .harness/config.toml, '
            'e.g. "pnpm dev --port {port}" (optional {inspector})'
        )
    if "{port}" not in server:
        raise core.Usage("[api] server must include {port}")

    stop_server(r)  # clear a stale / unhealthy pid without releasing the ledger binding
    fresh = all(row["key"] != r.key for row in _read_ledger(ledger_path(r.main)))
    port, inspector = claim_port(r.main, r.key, r.root, session=session)
    r.set(api_port=str(port), api_inspector=str(inspector))
    # Secrets drift vs main: warn only (cmp -s); never rewrite the worktree copy.
    for line in secrets_drift_warnings(r):
        note(line)
    # Local DB migrations (optional) after the pair is reserved, before boot.
    for line in run_migrate(r):
        note(line)
    with _booting(port):
        taken = fresh and tries > 1 and _port_listening(port)  # bound while this start waited its turn
        proc = None if taken else _boot(r, server, port, fresh and tries > 1)
    if proc is None:
        release_port(r.main, r.key)
        note(f"PORT {port} was taken by another process: trying the next one")
        return lines + start_server(r, session=session, tries=tries - 1)
    r.set(api_pid=str(proc.pid), api_port=str(port), api_inspector=str(inspector))
    update_ledger_pid(r.main, r.key, str(proc.pid), session=session)
    write_harness_port(r.root, port, inspector, proc.pid)
    r.journal("decided", f"api server on port {port} inspector {inspector}")
    note(f"SERVER up port={port} inspector={inspector} pid={proc.pid}")
    if not session:
        note(
            "WARN no owner session (set HARNESS_API_SESSION / CLAUDE_SESSION_ID "
            "or --session) — SessionEnd shutdown will not stop this server"
        )
    return lines


def cleanup(r) -> list[str]:
    return stop_server(r, release=True)


def serves(config: dict, method: str) -> bool:
    """Adapter hook: whether `server` can start what a Proof of this method calls."""
    return not method.startswith("mock") and bool(api_cfg(config)["server"])


@contextmanager
def server(r, method: str):
    """Adapter hook: this tree's own server, on a port of its own, for as long as the block lasts."""
    for row in _read_ledger(ledger_path(r.main)):
        if row["key"] == r.key:  # left by a Verifier that was killed
            _kill_pid(row.get("pid", ""))
    release_port(r.main, r.key)
    try:
        try:
            start_server(r, session=f"verifier-{r.key}")
        except core.Fail as e:
            log, kept = Path(r.root) / ".harness-dev.log", r.dir / "logs" / "server.log"
            if log.is_file():  # the worktree goes; the log has to stay
                kept.write_text(redact(log.read_text(errors="replace"), r))
            raise core.Fail(str(e).replace(str(log), str(kept)))
        yield
    finally:
        stop_server(r, release=True)


# ---------------------------------------------------------------- OpenAPI contract-diff

def _ops(path_item: dict) -> dict[str, dict]:
    if not isinstance(path_item, dict):
        return {}
    return {k.lower(): v for k, v in path_item.items() if k.lower() in HTTP_OPS and isinstance(v, dict)}


def _break_line(method: str, path: str, location: str, field: str, kind: str) -> str:
    """Stable schema-depth breaking line: METHOD path location field kind."""
    return f"{method.upper()} {path} {location} {field} {kind}"


_SCHEMA_REF_PREFIXES = ("#/definitions/", "#/components/schemas/")
_RESPONSE_REF_PREFIXES = ("#/components/responses/",)
_REQUEST_BODY_REF_PREFIXES = ("#/components/requestBodies/",)
_PARAMETER_REF_PREFIXES = ("#/components/parameters/",)


def _is_external_ref(ref: str) -> bool:
    return isinstance(ref, str) and ref and not ref.startswith("#")


def _deref_ref_object(
    obj: dict | None,
    doc: dict,
    allowed_prefixes: tuple[str, ...],
    *,
    _seen: frozenset[str] | None = None,
) -> tuple[dict | None, str | None]:
    """Resolve a same-document OpenAPI $ref object. Returns (obj, not_compared_reason)."""
    if not isinstance(obj, dict):
        return None, None
    seen = _seen if _seen is not None else frozenset()
    ref = obj.get("$ref")
    if not isinstance(ref, str) or not ref:
        return obj, None
    if _is_external_ref(ref):
        return None, "not compared (external $ref)"
    if not any(ref.startswith(p) for p in allowed_prefixes):
        return None, "not compared (unsupported $ref)"
    if ref in seen:
        return None, "not compared (circular $ref)"
    target = _resolve_schema_ref(doc, ref)
    if target is None:
        return None, "not compared (unresolved $ref)"
    return _deref_ref_object(target, doc, allowed_prefixes, _seen=seen | {ref})


def _merge_allof_parts(parts: list, doc: dict, seen: frozenset[str]) -> tuple[dict | None, str | None]:
    merged: dict = {"properties": {}, "required": []}
    for part in parts:
        if not isinstance(part, dict):
            continue
        norm, skip = _normalize_schema(part, doc, _seen=seen)
        if skip:
            return None, skip
        if norm is None:
            continue
        if "type" in norm and "type" not in merged:
            merged["type"] = norm["type"]
        if "enum" in norm:
            merged["enum"] = list(norm["enum"])
        for key, sub in _props(norm).items():
            merged["properties"][key] = sub
        for key in _required_set(norm):
            if key not in merged["required"]:
                merged["required"].append(key)
        if "items" in norm and "items" not in merged:
            merged["items"] = norm["items"]
    if not merged["required"]:
        merged.pop("required")
    if not merged["properties"]:
        merged.pop("properties")
    return merged, None


def _normalize_schema(
    schema: dict | None, doc: dict, *, _seen: frozenset[str] | None = None,
) -> tuple[dict | None, str | None]:
    """Resolve $ref, flatten allOf, refuse oneOf/anyOf as not compared."""
    if not isinstance(schema, dict):
        return None, None
    seen = _seen if _seen is not None else frozenset()
    resolved, skip = _deref_ref_object(schema, doc, _SCHEMA_REF_PREFIXES, _seen=seen)
    if skip:
        return None, skip
    if resolved is None:
        return None, None
    if "oneOf" in resolved or "anyOf" in resolved:
        return None, "not compared (oneOf/anyOf)"
    if "allOf" in resolved:
        parts = resolved.get("allOf")
        if not isinstance(parts, list):
            return None, "not compared (allOf)"
        # Sibling keywords next to allOf still count (OAS composition).
        sibling = {k: v for k, v in resolved.items() if k != "allOf"}
        merged, skip = _merge_allof_parts(list(parts) + ([sibling] if sibling else []), doc, seen)
        return merged, skip
    return resolved, None


def _json_content_schema(media: dict | None) -> dict | None:
    if not isinstance(media, dict):
        return None
    content = media.get("content")
    if not isinstance(content, dict):
        return None
    # Prefer application/json; else first JSON-ish media type with a schema object.
    for key in ("application/json", "application/*+json"):
        block = content.get(key)
        if isinstance(block, dict) and isinstance(block.get("schema"), dict):
            return block["schema"]
    for key, block in content.items():
        if not isinstance(block, dict):
            continue
        if "json" in str(key).lower() and isinstance(block.get("schema"), dict):
            return block["schema"]
    return None


def _resolve_media_object(
    obj: dict | None, doc: dict, allowed_prefixes: tuple[str, ...],
) -> tuple[dict | None, str | None]:
    """Dereference response / requestBody objects before reading content.schema."""
    return _deref_ref_object(obj, doc, allowed_prefixes)


def _resolve_param(param: dict, doc: dict) -> tuple[dict | None, str | None]:
    return _deref_ref_object(param, doc, _PARAMETER_REF_PREFIXES)


def _param_map(
    op: dict, path_item: dict | None, doc: dict,
) -> tuple[dict[tuple[str, str], dict], list[str]]:
    """Operation params override path-item params. Returns (map, not_compared reasons)."""
    out: dict[tuple[str, str], dict] = {}
    skips: list[str] = []

    def _ingest(params) -> None:
        if not isinstance(params, list):
            return
        for p in params:
            if not isinstance(p, dict):
                continue
            if isinstance(p.get("$ref"), str):
                resolved, skip = _resolve_param(p, doc)
                if skip:
                    skips.append(skip)
                    continue
                if resolved is None:
                    continue
            else:
                resolved = p
            name, loc = resolved.get("name"), resolved.get("in")
            if isinstance(name, str) and isinstance(loc, str):
                out[(loc, name)] = resolved

    if isinstance(path_item, dict):
        _ingest(path_item.get("parameters"))
    _ingest(op.get("parameters"))
    return out, skips


def _type_of(schema: dict) -> object:
    return schema.get("type")


def _enum_values(schema: dict) -> set:
    raw = schema.get("enum")
    if not isinstance(raw, list):
        return set()
    return set(raw)


def _required_set(schema: dict) -> set[str]:
    raw = schema.get("required") or []
    if not isinstance(raw, list):
        return set()
    return {k for k in raw if isinstance(k, str)}


def _props(schema: dict) -> dict[str, dict]:
    raw = schema.get("properties") or {}
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if isinstance(v, dict)}


def _not_compared_line(method: str, path: str, location: str, field_prefix: str, reason: str) -> str:
    if field_prefix:
        return f"{method.upper()} {path} {location} {field_prefix} {reason}"
    return f"{method.upper()} {path} {location} {reason}"


def _emit_one_sided_props(
    schema: dict,
    *,
    method: str,
    path: str,
    location: str,
    field_prefix: str,
    side: str,
    present: str,  # "base" | "head"
    breaking: list[str],
    changelog: list[str],
) -> None:
    for name in sorted(_props(schema)):
        child = f"{field_prefix}.{name}" if field_prefix else name
        if present == "base":
            if side == "response":
                breaking.append(_break_line(method, path, location, child, "field removed"))
            else:
                changelog.append(f"{method.upper()} {path} {location} {child} field removed")
        else:
            changelog.append(f"{method.upper()} {path} {location} {child} field added")


def _diff_schemas(
    base_schema: dict | None,
    head_schema: dict | None,
    *,
    base_doc: dict,
    head_doc: dict,
    method: str,
    path: str,
    location: str,
    field_prefix: str,
    side: str,  # "request" | "response"
    breaking: list[str],
    changelog: list[str],
) -> None:
    """Walk object properties / types / enums / required between two schemas."""
    b_res, b_skip = _normalize_schema(base_schema, base_doc)
    h_res, h_skip = _normalize_schema(head_schema, head_doc)
    if b_skip or h_skip:
        reason = b_skip or h_skip
        changelog.append(_not_compared_line(method, path, location, field_prefix, reason))
        return
    if b_res is None and h_res is None:
        return
    if b_res is None and h_res is not None:
        _emit_one_sided_props(
            h_res, method=method, path=path, location=location, field_prefix=field_prefix,
            side=side, present="head", breaking=breaking, changelog=changelog,
        )
        return
    if h_res is None and b_res is not None:
        _emit_one_sided_props(
            b_res, method=method, path=path, location=location, field_prefix=field_prefix,
            side=side, present="base", breaking=breaking, changelog=changelog,
        )
        return

    assert b_res is not None and h_res is not None

    b_type, h_type = _type_of(b_res), _type_of(h_res)
    if b_type is not None and h_type is not None and b_type != h_type:
        breaking.append(_break_line(method, path, location, field_prefix or ".", "type changed"))

    b_enum, h_enum = _enum_values(b_res), _enum_values(h_res)
    if b_enum or h_enum:
        removed = b_enum - h_enum
        added = h_enum - b_enum
        if removed:
            breaking.append(
                _break_line(method, path, location, field_prefix or ".", "enum value removed")
            )
        if added:
            changelog.append(
                f"{method.upper()} {path} {location} {field_prefix or '.'} enum value added"
            )

    b_props, h_props = _props(b_res), _props(h_res)
    for name in sorted(set(b_props) - set(h_props)):
        child = f"{field_prefix}.{name}" if field_prefix else name
        if side == "response":
            breaking.append(_break_line(method, path, location, child, "field removed"))
        else:
            changelog.append(f"{method.upper()} {path} {location} {child} field removed")
    for name in sorted(set(h_props) - set(b_props)):
        child = f"{field_prefix}.{name}" if field_prefix else name
        changelog.append(f"{method.upper()} {path} {location} {child} field added")

    if side == "request":
        for name in sorted(_required_set(h_res) - _required_set(b_res)):
            child = f"{field_prefix}.{name}" if field_prefix else name
            breaking.append(_break_line(method, path, location, child, "newly required"))

    for name in sorted(set(b_props) & set(h_props)):
        child = f"{field_prefix}.{name}" if field_prefix else name
        _diff_schemas(
            b_props[name], h_props[name],
            base_doc=base_doc, head_doc=head_doc,
            method=method, path=path, location=location,
            field_prefix=child, side=side,
            breaking=breaking, changelog=changelog,
        )

    # Array items
    if "items" in b_res or "items" in h_res:
        b_items = b_res.get("items") if isinstance(b_res.get("items"), dict) else None
        h_items = h_res.get("items") if isinstance(h_res.get("items"), dict) else None
        if b_items is not None or h_items is not None:
            child = f"{field_prefix}[]" if field_prefix else "[]"
            _diff_schemas(
                b_items, h_items,
                base_doc=base_doc, head_doc=head_doc,
                method=method, path=path, location=location,
                field_prefix=child, side=side,
                breaking=breaking, changelog=changelog,
            )


def _diff_parameters(
    b_op: dict, h_op: dict, *,
    b_path_item: dict | None, h_path_item: dict | None,
    base_doc: dict, head_doc: dict,
    method: str, path: str,
    breaking: list[str], changelog: list[str],
) -> None:
    b_map, b_skips = _param_map(b_op, b_path_item, base_doc)
    h_map, h_skips = _param_map(h_op, h_path_item, head_doc)
    for skip in b_skips + h_skips:
        changelog.append(f"{method.upper()} {path} parameter {skip}")
    for key in sorted(set(h_map) - set(b_map)):
        loc, name = key
        param = h_map[key]
        if param.get("required") is True:
            breaking.append(
                _break_line(method, path, f"parameter.{loc}", name, "newly required")
            )
        else:
            changelog.append(
                f"{method.upper()} {path} parameter.{loc} {name} parameter added"
            )
    for key in sorted(set(b_map) - set(h_map)):
        loc, name = key
        changelog.append(
            f"{method.upper()} {path} parameter.{loc} {name} parameter removed"
        )
    for key in sorted(set(b_map) & set(h_map)):
        loc, name = key
        b_p, h_p = b_map[key], h_map[key]
        location = f"parameter.{loc}"
        if b_p.get("required") is not True and h_p.get("required") is True:
            breaking.append(_break_line(method, path, location, name, "newly required"))
        b_schema = b_p.get("schema") if isinstance(b_p.get("schema"), dict) else None
        h_schema = h_p.get("schema") if isinstance(h_p.get("schema"), dict) else None
        if b_schema is not None or h_schema is not None:
            _diff_schemas(
                b_schema, h_schema,
                base_doc=base_doc, head_doc=head_doc,
                method=method, path=path, location=location,
                field_prefix=name, side="request",
                breaking=breaking, changelog=changelog,
            )


def _diff_operation_schemas(
    b_op: dict, h_op: dict, *,
    b_path_item: dict | None, h_path_item: dict | None,
    base_doc: dict, head_doc: dict,
    method: str, path: str,
    breaking: list[str], changelog: list[str],
) -> None:
    _diff_parameters(
        b_op, h_op,
        b_path_item=b_path_item, h_path_item=h_path_item,
        base_doc=base_doc, head_doc=head_doc,
        method=method, path=path, breaking=breaking, changelog=changelog,
    )

    b_body_raw = b_op.get("requestBody") if isinstance(b_op.get("requestBody"), dict) else None
    h_body_raw = h_op.get("requestBody") if isinstance(h_op.get("requestBody"), dict) else None
    b_body, b_body_skip = _resolve_media_object(b_body_raw, base_doc, _REQUEST_BODY_REF_PREFIXES)
    h_body, h_body_skip = _resolve_media_object(h_body_raw, head_doc, _REQUEST_BODY_REF_PREFIXES)
    if b_body_skip or h_body_skip:
        changelog.append(
            _not_compared_line(
                method, path, "request.body", "", b_body_skip or h_body_skip or "",
            )
        )
    else:
        b_req = _json_content_schema(b_body)
        h_req = _json_content_schema(h_body)
        if b_req is not None or h_req is not None:
            _diff_schemas(
                b_req, h_req,
                base_doc=base_doc, head_doc=head_doc,
                method=method, path=path, location="request.body",
                field_prefix="", side="request",
                breaking=breaking, changelog=changelog,
            )

    b_resps = b_op.get("responses") if isinstance(b_op.get("responses"), dict) else {}
    h_resps = h_op.get("responses") if isinstance(h_op.get("responses"), dict) else {}
    for code in sorted(set(b_resps) & set(h_resps), key=str):
        b_raw = b_resps[code] if isinstance(b_resps[code], dict) else None
        h_raw = h_resps[code] if isinstance(h_resps[code], dict) else None
        b_media, b_skip = _resolve_media_object(b_raw, base_doc, _RESPONSE_REF_PREFIXES)
        h_media, h_skip = _resolve_media_object(h_raw, head_doc, _RESPONSE_REF_PREFIXES)
        location = f"response.{code}"
        if b_skip or h_skip:
            changelog.append(
                _not_compared_line(method, path, location, "", b_skip or h_skip or "")
            )
            continue
        b_schema = _json_content_schema(b_media)
        h_schema = _json_content_schema(h_media)
        if b_schema is None and h_schema is None:
            continue
        _diff_schemas(
            b_schema, h_schema,
            base_doc=base_doc, head_doc=head_doc,
            method=method, path=path, location=location,
            field_prefix="", side="response",
            breaking=breaking, changelog=changelog,
        )


def diff_openapi(base: dict, head: dict) -> dict:
    """Compare two OpenAPI docs. Returns breaking + changelog line lists.

    Path/method/status removals keep the legacy line form. Schema-depth findings
    use ``METHOD path location field kind`` so ticket contracts can quote them.
    Follows same-document schema/response/requestBody/parameter ``$ref`` and
    flattens ``allOf``; ``oneOf``/``anyOf`` and cross-file refs are not compared.
    """
    breaking: list[str] = []
    changelog: list[str] = []
    base_paths = base.get("paths") or {}
    head_paths = head.get("paths") or {}
    if not isinstance(base_paths, dict):
        base_paths = {}
    if not isinstance(head_paths, dict):
        head_paths = {}

    for path in sorted(set(base_paths) - set(head_paths)):
        breaking.append(f"removed path {path}")
    for path in sorted(set(head_paths) - set(base_paths)):
        changelog.append(f"added path {path}")

    for path in sorted(set(base_paths) & set(head_paths)):
        b_item = base_paths[path] if isinstance(base_paths[path], dict) else {}
        h_item = head_paths[path] if isinstance(head_paths[path], dict) else {}
        b_ops, h_ops = _ops(b_item), _ops(h_item)
        for method in sorted(set(b_ops) - set(h_ops)):
            breaking.append(f"removed {method.upper()} {path}")
        for method in sorted(set(h_ops) - set(b_ops)):
            changelog.append(f"added {method.upper()} {path}")
        for method in sorted(set(b_ops) & set(h_ops)):
            b_codes = set((b_ops[method].get("responses") or {}))
            h_codes = set((h_ops[method].get("responses") or {}))
            for code in sorted(b_codes - h_codes, key=str):
                breaking.append(f"removed response {code} on {method.upper()} {path}")
            for code in sorted(h_codes - b_codes, key=str):
                changelog.append(f"added response {code} on {method.upper()} {path}")
            _diff_operation_schemas(
                b_ops[method], h_ops[method],
                b_path_item=b_item, h_path_item=h_item,
                base_doc=base, head_doc=head,
                method=method, path=path,
                breaking=breaking, changelog=changelog,
            )
    return {"breaking": breaking, "changelog": changelog}


def attribute_diffs(prod: dict, generated: dict) -> dict:
    """Keep only findings present in both prod-vs-head and generated-vs-head.

    Prod-only lines are main-vs-prod drift (Notes). Real branch impact appears in both.
    """
    prod_breaking = list(prod.get("breaking") or [])
    prod_changelog = list(prod.get("changelog") or [])
    gen_breaking = set(generated.get("breaking") or [])
    gen_changelog = set(generated.get("changelog") or [])
    breaking = [line for line in prod_breaking if line in gen_breaking]
    changelog = [line for line in prod_changelog if line in gen_changelog]
    notes = [line for line in prod_breaking if line not in gen_breaking]
    notes += [line for line in prod_changelog if line not in gen_changelog]
    return {"breaking": breaking, "changelog": changelog, "notes": notes}


def _parse_spec_text(text: str, label: str) -> dict:
    text = text.lstrip("\ufeff")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise core.Fail(f"OpenAPI at {label} is not JSON: {e}") from e
    if not isinstance(data, dict):
        raise core.Fail(f"OpenAPI at {label} must be an object")
    return data


def load_openapi_source(source: str, *, main: Path | None = None) -> dict:
    """Load an OpenAPI doc from a local path or http(s) URL."""
    import urllib.error
    import urllib.request
    if source.startswith(("http://", "https://")):
        req = urllib.request.Request(source, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read().decode()
        except urllib.error.URLError as e:
            raise core.Fail(f"failed to fetch OpenAPI from {source}: {e}") from e
        return _parse_spec_text(body, source)
    path = Path(source)
    if not path.is_absolute() and main is not None:
        path = main / path
    if not path.exists():
        raise core.Fail(f"OpenAPI source not found: {source}")
    try:
        text = path.read_text()
    except OSError as e:
        raise core.Fail(f"cannot read OpenAPI source {source}: {e}") from e
    return _parse_spec_text(text, str(path))


def fetch_run_openapi(r) -> dict:
    """GET the run's OpenAPI document from its ledger-assigned localhost server."""
    import urllib.error
    import urllib.request
    s = r.state()
    port = s.api_port
    if not port:
        raise core.Usage("no api_port on run — start the server with `harness api server start` first")
    if not (s.api_pid and _pid_alive(s.api_pid)):
        raise core.Fail(f"api server is not up on port {port}")
    path = openapi_path(r.config)
    url = openapi_url(port, path)
    req = urllib.request.Request(url, headers=bearer_headers(r))
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode()
    except urllib.error.HTTPError as e:
        raise core.Fail(f"failed to fetch OpenAPI from {url}: HTTP {e.code}") from e
    except urllib.error.URLError as e:
        raise core.Fail(f"failed to fetch OpenAPI from {url}: {e}") from e
    return _parse_spec_text(body, url)


def load_generated_base(main: Path, base_ref: str) -> dict:
    """Read an OpenAPI JSON file from the base git revision (not a live prod dump)."""
    rev = base_ref
    if core.git_run(main, "rev-parse", "--verify", "--quiet", rev).returncode != 0:
        raise core.Fail(f"base ref not found: {base_ref}")
    for name in OPENAPI_REPO_FILES:
        show = core.git_run(main, "show", f"{rev}:{name}")
        if show.returncode == 0 and show.stdout.strip():
            return _parse_spec_text(show.stdout, f"{rev}:{name}")
    raise core.Fail(
        f"no OpenAPI JSON file ({', '.join(OPENAPI_REPO_FILES)}) at {base_ref}; "
        "pass --base <url-or-path> or commit openapi.json on the base branch"
    )


def write_contract_artifacts(
    out_dir: Path, base: dict, head: dict, result: dict, *, fingerprint: str,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "base.json").write_text(json.dumps(base, indent=2) + "\n")
    (out_dir / "head.json").write_text(json.dumps(head, indent=2) + "\n")
    (out_dir / "breaking.txt").write_text(
        ("\n".join(result["breaking"]) + "\n") if result["breaking"] else ""
    )
    (out_dir / "changelog.txt").write_text(
        ("\n".join(result["changelog"]) + "\n") if result["changelog"] else ""
    )
    if "notes" in result:
        (out_dir / "notes.txt").write_text(
            ("\n".join(result["notes"]) + "\n") if result["notes"] else ""
        )
    # Stamp the build the diff ran against so `done` can require this exact tree.
    (out_dir / "build.txt").write_text(fingerprint + "\n")


def _default_base_ref(r) -> str:
    state = r.state()
    if state.base_kind == "hotfix":  # the run started at the deployed commit, not at repo.base
        return state.must(core.State.base_sha)
    repo = r.config.get("repo", {})
    return f"{repo.get('remote', 'origin')}/{repo.get('base', 'main')}"


# ---------------------------------------------------------------- live upstream-probe (deep-dive §8.4)

PROBE_BODY_LINES = 40
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})
_JSON_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}
# Diff-path hints for §8.4 negative companions (auth / bad-input).
# Auth uses path segments so `authors/` does not false-positive on `auth`.
_AUTH_SEGMENTS = frozenset({
    "auth", "authoriz", "authorization", "authenticate", "authentication",
    "permission", "permissions", "rbac", "acl", "bearer", "jwt",
    "requireauth",
})
_AUTH_SUBSTRINGS = ("authoriz", "require-auth", "require_auth", "requireauth")
# Validation: segment tokens + a few path substrings. Avoid bare "validat" so
# revalidate/invalidate (Next.js etc.) do not false-trigger companions.
_VALIDATION_SEGMENTS = frozenset({
    "validate", "validation", "validator", "validators", "validateinput",
    "validatebody", "sanitize", "sanitizer", "zod", "joi", "yup", "dto",
})
_VALIDATION_SUBSTRINGS = (
    "request-schema", "request_schema", "validateinput", "validatebody",
    "validate_", "validate-", ".validate.",
)
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})
_AUTH_NEGATIVE_STATUSES = frozenset({401, 403})
_VALIDATION_NEGATIVE_STATUSES = frozenset({400, 422})
_INVALID_BODY = b'{"__harness_invalid":true}'


def _path_segments(path: str) -> set[str]:
    return {s for s in re.split(r"[/\\._-]+", path.lower()) if s}


def classify_negative_paths(paths: list[str] | tuple[str, ...]) -> tuple[bool, bool]:
    """Return (auth_touched, validation_touched) for repo-relative changed paths."""
    auth = False
    validation = False
    for raw in paths:
        p = str(raw).replace("\\", "/").lower()
        segs = _path_segments(p)
        if not auth and (segs & _AUTH_SEGMENTS or any(h in p for h in _AUTH_SUBSTRINGS)):
            auth = True
        if not validation and (
            segs & _VALIDATION_SEGMENTS or any(h in p for h in _VALIDATION_SUBSTRINGS)
        ):
            validation = True
        if auth and validation:
            break
    return auth, validation


def resolve_negative_paths(r, a) -> list[str]:
    """Union of --path and --changed-since (default origin/<repo.base>), like coverage-map."""
    paths: list[str] = list(getattr(a, "path", None) or [])
    changed_since = getattr(a, "changed_since", None)
    if changed_since is None and not paths:
        changed_since = _default_base_ref(r)
    if changed_since:
        paths = sorted(set(paths) | set(git_changed_paths(r.root, changed_since)))
    return paths


_ALLOWED_REF_PREFIXES = ("#/definitions/", "#/components/schemas/")
_KNOWN_JSON_TYPES = frozenset({"object", "array", "string", "number", "integer", "boolean", "null"})


def validate_json_schema(
    instance, schema: dict, *, root: dict | None = None, path: str = "$",
    _refs: frozenset[str] | None = None,
) -> list[str]:
    """Stdlib-only JSON Schema subset for probe shape checks (deep-dive §8.4).

    Supports ``type``, ``required``, ``properties``, ``items``, ``enum``,
    ``additionalProperties`` (bool only), and same-document ``$ref`` to
    ``#/definitions/…`` or ``#/components/schemas/…``. No format / $defs / oneOf.
    """
    if not isinstance(schema, dict):
        return [f"{path}: schema must be an object"]
    root = root if root is not None else schema
    seen = _refs if _refs is not None else frozenset()
    ref = schema.get("$ref")
    if isinstance(ref, str):
        if not any(ref.startswith(p) for p in _ALLOWED_REF_PREFIXES):
            return [f"{path}: $ref must target #/definitions/… or #/components/schemas/… (got {ref})"]
        if ref in seen:
            return [f"{path}: circular $ref {ref}"]
        target = _resolve_schema_ref(root, ref)
        if target is None:
            return [f"{path}: unresolved $ref {ref}"]
        return validate_json_schema(
            instance, target, root=root, path=path, _refs=seen | {ref},
        )

    errors: list[str] = []
    expected = schema.get("type")
    if expected is not None:
        types = expected if isinstance(expected, list) else [expected]
        for t in types:
            if t not in _KNOWN_JSON_TYPES:
                errors.append(f"{path}: unknown type {t!r}")
                return errors
        if not any(_json_type_matches(instance, t) for t in types):
            errors.append(f"{path}: expected type {expected}, got {_json_type_name(instance)}")
            return errors

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: value not in enum")

    if isinstance(instance, dict):
        required = schema.get("required") or []
        if isinstance(required, list):
            for key in required:
                if key not in instance:
                    errors.append(f"{path}: missing required property {key}")
        props = schema.get("properties") or {}
        if isinstance(props, dict):
            for key, sub in props.items():
                if key in instance and isinstance(sub, dict):
                    errors.extend(
                        validate_json_schema(
                            instance[key], sub, root=root, path=f"{path}.{key}",
                            _refs=seen,
                        )
                    )
        addl = schema.get("additionalProperties", True)
        if addl is False:
            allowed = set(props) if isinstance(props, dict) else set()
            for key in instance:
                if key not in allowed:
                    errors.append(f"{path}: additional property not allowed: {key}")
        elif addl is not True:
            errors.append(f"{path}: additionalProperties must be a boolean in this subset")

    if isinstance(instance, list) and "items" in schema:
        items = schema["items"]
        if isinstance(items, dict):
            for i, val in enumerate(instance):
                errors.extend(
                    validate_json_schema(
                        val, items, root=root, path=f"{path}[{i}]", _refs=seen,
                    )
                )
    return errors


def _json_type_name(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int) and not isinstance(value, bool):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _json_type_matches(value, expected: str) -> bool:
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return (isinstance(value, (int, float)) and not isinstance(value, bool))
    if expected == "boolean":
        return isinstance(value, bool)
    py = _JSON_TYPES.get(expected)
    if py is None:
        return False
    return isinstance(value, py)


def _resolve_schema_ref(root: dict, ref: str) -> dict | None:
    if not ref.startswith("#/"):
        return None
    cur: object = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur if isinstance(cur, dict) else None


def load_probe_schema(r, schema_path: str) -> dict:
    """Load a JSON Schema file from an absolute path or the worktree root."""
    raw = (schema_path or "").strip()
    if not raw:
        raise core.Usage("api probe --schema needs a JSON Schema file path")
    path = Path(raw)
    if not path.is_absolute():
        path = r.root / path
    if not path.is_file():
        raise core.Fail(f"api probe schema not found: {schema_path}")
    try:
        text = path.read_text()
    except OSError as e:
        raise core.Fail(f"cannot read api probe schema {schema_path}: {e}") from e
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except json.JSONDecodeError as e:
        raise core.Fail(f"api probe schema is not JSON: {e}") from e
    if not isinstance(data, dict):
        raise core.Fail("api probe schema must be a JSON object")
    return data


def _probe_body_lines(body: str, limit: int = PROBE_BODY_LINES) -> str:
    """At most ``limit`` body lines for calls.md (deep-dive §8.4)."""
    lines = body.splitlines()
    if len(lines) <= limit:
        return body
    return "\n".join(lines[:limit])


def probe_host_allowed(url: str, *, has_secret: bool) -> bool:
    """Secret-bearing probes may only hit localhost or https (deep-dive §8.4)."""
    if not has_secret:
        return True
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in _LOCAL_HOSTS:
        return True
    return parsed.scheme.lower() == "https"


def resolve_probe_url(r, target: str) -> str:
    """Expand ``{port}`` and turn a path into ``http://127.0.0.1:{port}<path>``."""
    raw = (target or "").strip()
    if not raw:
        raise core.Usage("api probe needs a path or URL target")
    expanded = core.expand(raw, r) if ("{" in raw and "}" in raw) else raw
    if re.match(r"^https?://", expanded, re.I):
        return expanded
    path = expanded if expanded.startswith("/") else f"/{expanded}"
    port = r.state().api_port
    if not port:
        raise core.Usage("no api_port on run — start the server with `harness api server start` first")
    return openapi_url(port, path)


def _probe_bearer(r, bearer_var: str = "") -> tuple[str, str]:
    """Return (Authorization value or '', secret value used) — script-side only."""
    names: list[str] = []
    if bearer_var:
        names = [bearer_var]
    else:
        configured = api_cfg(r.config).get("redact_env") or []
        if isinstance(configured, str):
            configured = [configured]
        names = [str(n) for n in configured]
    for name in names:
        val = os.environ.get(str(name), "")
        if val:
            return f"Bearer {val}", val
    return "", ""


def _probe_opener():
    """The default handlers, without following redirects: Authorization would hop to a new host."""
    import urllib.error
    import urllib.request

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def http_error_302(self, req, fp, code, msg, headers):
            raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)

        http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302

    return urllib.request.build_opener(NoRedirect)


def run_probe(
    r, target: str, *, method: str = "GET", save: str = "A1", bearer_var: str = "",
    schema_path: str = "",
    include_auth: bool = True,
    body: bytes | None = None,
    expect_statuses: set[int] | frozenset[int] | None = None,
) -> list[str]:
    """Hit one live URL; write redacted calls/<save>.json + calls.md. Returns status lines.

    When ``schema_path`` is set, validate the raw JSON body against that schema after
    saving the call (shape items — deep-dive §8.4). Raises ``h.Fail`` on mismatch.
    ``include_auth=False`` omits Authorization (auth negatives). ``body`` is sent as the
    request entity (validation negatives). ``expect_statuses`` fails when the status is
    outside the set (after the call artifact is written).
    """
    import urllib.error
    import urllib.request
    # Load schema before the HTTP call so a bad path never leaves partial call artifacts.
    schema = load_probe_schema(r, schema_path) if schema_path else None
    url = resolve_probe_url(r, target)
    # Host refusal keys off whether a secret *exists*, even when Authorization is omitted.
    auth_header_full, secret_for_policy = _probe_bearer(r, bearer_var)
    auth_header = auth_header_full if include_auth else ""
    secret = secret_for_policy if include_auth else ""
    has_secret = bool(secret_for_policy)
    if not probe_host_allowed(url, has_secret=has_secret):
        raise core.Fail(
            "api probe refuses secret-bearing calls to non-localhost / non-https hosts "
            f"(got {urllib.parse.urlparse(url).scheme}://{urllib.parse.urlparse(url).netloc})"
        )
    method = (method or "GET").upper()
    headers = {"Accept": "application/json"}
    if auth_header:
        headers["Authorization"] = auth_header
    data = body
    if data is not None:
        headers["Content-Type"] = "application/json"
    # Inject auth via Request headers (never argv) — mirrors deep-dive mode-0600 header file.
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    status = 0
    resp_body = ""
    try:
        with _probe_opener().open(req, timeout=30) as resp:
            status = int(getattr(resp, "status", 200))
            raw = resp.read()
            try:
                resp_body = raw.decode("utf-8")
            except UnicodeDecodeError:
                resp_body = raw.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        # 3xx from _probe_opener: do not save a partial call that "succeeded" via hop.
        if 300 <= int(e.code) < 400:
            loc = e.headers.get("Location", "") if e.headers else ""
            try:
                e.close()
            except Exception:
                pass
            raise core.Fail(
                f"api probe refuses redirects (would follow to {loc or 'unknown'})"
            ) from e
        status = int(e.code)
        try:
            raw = e.read()
            resp_body = raw.decode("utf-8", errors="replace")
        except Exception:
            resp_body = ""
        try:
            e.close()
        except Exception:
            pass
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise core.Fail(f"api probe failed: {e}") from e

    secrets = secret_values(r)
    if secret_for_policy and secret_for_policy not in secrets:
        secrets = [*secrets, secret_for_policy]
    if secret and secret not in secrets:
        secrets = [*secrets, secret]
    req_note = f"{method} {url}"
    if data is not None:
        try:
            req_note += " body=" + data.decode("utf-8")
        except UnicodeDecodeError:
            req_note += " body=<binary>"
    request_line = redact_auth(req_note, secrets)
    body_redacted = redact_auth(resp_body, secrets)
    item = Path(save).stem or "A1"
    calls_dir = r.dir / "verify" / "calls"
    calls_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "request": request_line,
        "status": status,
        "body": body_redacted,
    }
    (calls_dir / f"{item}.json").write_text(json.dumps(payload, indent=2) + "\n")
    md_body = _probe_body_lines(body_redacted)
    entry = f"## {item}\n{request_line}\nstatus: {status}\n{md_body}".rstrip() + "\n"
    probe_line = f"PROBE {item} {status} → {calls_dir / (item + '.json')}"
    lines = [probe_line]

    if schema is not None:
        schema_errors: list[str] = []
        try:
            parsed = json.loads(resp_body)
        except json.JSONDecodeError as e:
            schema_errors = [f"$: response body is not JSON: {e}"]
        else:
            schema_errors = validate_json_schema(parsed, schema)
        err_path = calls_dir / f"{item}.schema.txt"
        if schema_errors:
            err_text = redact_auth("\n".join(schema_errors) + "\n", secrets)
            err_path.write_text(err_text)
            schema_note = f"SCHEMA fail → {err_path}"
            entry += f"{schema_note}\n"
            md_path = r.dir / "verify" / "calls.md"
            with md_path.open("a") as f:
                f.write(entry + "\n")
            # Print PROBE first so stdout still shows the saved call on shape failure.
            print(probe_line)
            raise core.Fail(schema_note)
        if err_path.exists():
            err_path.unlink()
        entry += "SCHEMA ok\n"
        lines.append("SCHEMA ok")

    # Sibling of calls/ (deep-dive verify layout): verify/calls.md + verify/calls/A1.json
    md_path = r.dir / "verify" / "calls.md"
    with md_path.open("a") as f:
        f.write(entry + "\n")

    if expect_statuses is not None and status not in expect_statuses:
        wanted = ",".join(str(s) for s in sorted(expect_statuses))
        # Print PROBE first (same shape as SCHEMA fail) so stdout still shows the saved call.
        print(probe_line)
        raise core.Fail(
            f"PROBE {item} expected status {{{wanted}}}, got {status} → "
            f"{calls_dir / (item + '.json')}"
        )
    return lines


def run_probe_negatives(
    r, target: str, *, method: str, save: str, bearer_var: str, paths: list[str],
) -> list[str]:
    """Companion auth / bad-input calls when the diff touches those areas (§8.4).

    Runs every indicated companion even if an earlier one fails status expectations,
    then re-raises the first failure so both artifacts stay on disk for evidence.
    """
    auth_touched, validation_touched = classify_negative_paths(paths)
    if not auth_touched and not validation_touched:
        return ["NEGATIVES skipped (diff does not touch auth/validation)"]
    lines: list[str] = []
    first_err: BaseException | None = None
    stem = Path(save).stem or "A1"
    method_u = (method or "GET").upper()

    def _capture(fn):
        nonlocal first_err
        try:
            lines.extend(fn())
        except Exception as e:
            if first_err is None:
                first_err = e

    if auth_touched:
        _capture(lambda: run_probe(
            r, target,
            method=method_u,
            save=f"{stem}-noauth",
            bearer_var=bearer_var,
            include_auth=False,
            expect_statuses=_AUTH_NEGATIVE_STATUSES,
        ))
    if validation_touched:
        if method_u not in _BODY_METHODS:
            lines.append(
                "NEGATIVES validation skipped (method has no body; use POST/PUT/PATCH)"
            )
        else:
            _capture(lambda: run_probe(
                r, target,
                method=method_u,
                save=f"{stem}-bad",
                bearer_var=bearer_var,
                include_auth=True,
                body=_INVALID_BODY,
                expect_statuses=_VALIDATION_NEGATIVE_STATUSES,
            ))
    if first_err is not None:
        raise first_err
    return lines


def cmd_probe(a) -> int:
    r = core.Run(a.key).require()
    target = getattr(a, "target", "") or ""
    method = getattr(a, "method", "") or "GET"
    save = getattr(a, "save", "") or "A1"
    bearer_var = getattr(a, "bearer_var", "") or ""
    schema_path = getattr(a, "schema", "") or ""
    do_negatives = bool(getattr(a, "negatives", False))
    paths_arg = list(getattr(a, "path", None) or [])
    changed_since = getattr(a, "changed_since", None)
    if (paths_arg or changed_since is not None) and not do_negatives:
        raise core.Usage("--path / --changed-since require --negatives")
    for line in run_probe(
        r, target, method=method, save=save, bearer_var=bearer_var,
        schema_path=schema_path,
    ):
        print(line)
    if do_negatives:
        paths = resolve_negative_paths(r, a)
        for line in run_probe_negatives(
            r, target, method=method, save=save, bearer_var=bearer_var, paths=paths,
        ):
            print(line)
    return 0


def cmd_contract_diff(a) -> int:
    r = core.Run(a.key).require()
    base_source = getattr(a, "base", None) or api_cfg(r.config).get("contract_base") or ""
    generated = bool(getattr(a, "generated", False))
    attribute = bool(getattr(a, "attribute", False))
    base_ref_arg = getattr(a, "base_ref", "") or ""
    if attribute and generated:
        raise core.Usage(
            "--attribute loads the generated base automatically; "
            "pass --base / [api] contract_base without --generated"
        )
    if attribute and not base_source:
        raise core.Usage("--attribute requires --base / [api] contract_base")
    if base_ref_arg and not generated and not attribute:
        raise core.Usage("--base-ref requires --generated or --attribute")
    if base_source and generated:
        raise core.Usage("pass either --base / [api] contract_base or --generated, not both")
    if not base_source and not generated:
        raise core.Usage(
            "pass --base <url-or-path>, set [api] contract_base, or use --generated "
            "to load OpenAPI from the base git ref"
        )

    head = fetch_run_openapi(r)
    if generated:
        base_ref = base_ref_arg or _default_base_ref(r)
        base = load_generated_base(r.main, base_ref)
        result = diff_openapi(base, head)
    else:
        base = load_openapi_source(str(base_source), main=r.main)
        prod_result = diff_openapi(base, head)
        if attribute:
            base_ref = base_ref_arg or _default_base_ref(r)
            generated_base = load_generated_base(r.main, base_ref)
            generated_result = diff_openapi(generated_base, head)
            result = attribute_diffs(prod_result, generated_result)
            # Keep prod as base.json so artifacts show what --base compared against.
        else:
            result = prod_result

    out_dir = r.dir / "verify" / "contract"
    write_contract_artifacts(out_dir, base, head, result, fingerprint=r.build_fingerprint())
    note_n = len(result.get("notes") or [])
    r.journal(
        "decided",
        f"contract-diff breaking={len(result['breaking'])} changelog={len(result['changelog'])}"
        + (f" notes={note_n}" if attribute else ""),
    )
    if result["breaking"]:
        print(f"CONTRACT breaking ({len(result['breaking'])}) → {out_dir / 'breaking.txt'}")
        for line in result["breaking"]:
            print(f"  - {line}")
        if note_n:
            print(f"CONTRACT notes ({note_n} main-vs-prod drift) → {out_dir / 'notes.txt'}")
        return 1
    print(f"CONTRACT ok → {out_dir}")
    if note_n:
        print(f"CONTRACT notes ({note_n} main-vs-prod drift) → {out_dir / 'notes.txt'}")
    return 0


def openapi_configured(r) -> bool:
    """True when this repo opted into an OpenAPI contract.

    The default path inside ``api_cfg`` does not count: every API repo would
    look configured. A signal is an explicit ``[api] openapi`` or
    ``[api] contract_base``, or an OpenAPI/swagger file in the worktree.
    """
    api = r.config.get("api") or {}
    if str(api.get("openapi") or "").strip():
        return True
    if str(api.get("contract_base") or "").strip():
        return True
    wt = r.state().worktree
    root = Path(wt) if wt else r.main
    return any((root / name).is_file() for name in API_MARKERS)


def _contract_text(r) -> str:
    contract = r.contract()
    if not contract:
        return ""
    return contract.get("text") or ""


def _short_build(build: str) -> str:
    """12-char fingerprint. A legacy ``-dirty`` suffix stays visible on old stamps."""
    if build.endswith("-dirty"):
        return build[:12] + "-dirty"
    return build[:12]


def _breaking_lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return [line.strip() for line in path.read_text().splitlines() if line.strip()]


def contract_gate(r) -> list[str]:
    """Require a contract diff for the final build when OpenAPI is configured.

    Breaking lines must match ``## Breaking changes`` exactly and appear in the
    handoff. A declared line the diff does not contain is a warning.
    """
    if not openapi_configured(r):
        print("contract diff skipped: no OpenAPI configured")
        return []

    out_dir = r.dir / "verify" / "contract"
    build = r.build_fingerprint()
    stamped = ""
    stamp_path = out_dir / "build.txt"
    if stamp_path.is_file():
        stamped = stamp_path.read_text().strip()
    if stamped != build or not (out_dir / "breaking.txt").is_file():
        detail = f" (stamped {_short_build(stamped)})" if stamped else ""
        return [
            f"no contract diff for the final build {_short_build(build)}{detail}: "
            f"run `harness.py api contract-diff {r.key}`"
        ]

    breaking = _breaking_lines(out_dir / "breaking.txt")
    declared = core.contract_section_lines(_contract_text(r), "breaking changes")
    declared_set = set(declared)
    breaking_set = set(breaking)
    problems = [
        f"undeclared breaking change: {line}"
        for line in breaking
        if line not in declared_set
    ]
    handoff_path = r.dir / "handoff.md"
    handoff = handoff_path.read_text() if handoff_path.is_file() else ""
    problems += [
        f"declared break missing from handoff: {line}"
        for line in core.handoff_omits(handoff, declared)
    ]
    for line in declared:
        if line not in breaking_set:
            print(f"WARN declared break not in diff: {line}")
    return problems


def _marker_at(main: Path, ref: str) -> bool:
    return bool(core.git_run(main, "ls-tree", "--name-only", ref, "--", *API_MARKERS).stdout.strip())


def contract_look(c, start) -> dict | None:
    """The OpenAPI document this tree's own server gives. None when neither it nor the base has a contract.

    The base's markers count on the PR head too: deleting the document must not switch the gate off.
    """
    if not openapi_configured(c) and not _marker_at(c.main, c.state().must(core.State.base_sha)):
        return None
    if not api_cfg(c.config)["server"]:
        raise core.Fail("OpenAPI is configured and the base's config has no `[api] server` to take it from")
    start("api")
    return fetch_run_openapi(c)


def released_spec(c) -> dict | None:
    """The document at `[api] contract_base`, or None when a run could have written what is there.

    A path is read as it is on the base. A file outside the repo and a local address are not used.
    """
    source = str(api_cfg(c.config)["contract_base"] or "")
    try:
        if source.startswith(("http://", "https://")):
            host = (urllib.parse.urlparse(source).hostname or "").lower()
            return None if host in _LOCAL_HOSTS else load_openapi_source(source)
        if not source or Path(source).is_absolute():
            return None
        where = f"{c.state().must(core.State.base_sha)}:{os.path.normpath(source)}"
        shown = core.git_run(c.main, "show", where)
        return None if shown.returncode else _parse_spec_text(shown.stdout, where)
    except (core.Fail, OSError, ValueError):
        return None


def contract_again(c, ev) -> list[str] | None:
    """The contract diff, from a server on the PR head and one where it left the base.

    With `[api] contract_base`, only what also breaks the released API counts, as in `--attribute`: nobody uses what
    was never released. Without a released document to read, every break counts.
    """
    seen = ev.seen.get("contract diff", {})
    head, base = seen.get("head"), seen.get("base")
    if head is None:
        return None
    result = diff_openapi(base, head) if base is not None else {"breaking": []}  # the PR brings the first contract
    released = released_spec(c) if result["breaking"] else None
    if released is not None:
        result = attribute_diffs(diff_openapi(released, head), result)
    declared = ev.declared("breaking changes")
    undeclared = [f"undeclared breaking change: {line}" for line in result["breaking"] if line not in declared]
    if undeclared:
        undeclared[-1] += ev.hint("breaking changes")
    return undeclared


GATES = (Gate("contract diff", contract_gate, again=contract_again, look=contract_look),)


def check_method(r) -> str:
    """Adapter hook: what a `{port}` or `{inspector}` check command calls, as a Proof method."""
    return "api"


def doctor_checks(main: Path, cfg: dict) -> list:
    def server_cmd():
        server = api_cfg(cfg)["server"]
        if not server:
            return "set [api] server with a {port} placeholder"
        if "{port}" not in server:
            return "[api] server must include {port}"
        return ""

    def secrets_copy():
        # Secrets stay out of model context: copy by script, and keep them off the base commit.
        names = root_secret_files(main)
        listed = list(cfg.get("worktree", {}).get("copy", []))
        missing = [f for f in names if f not in listed]
        unignored = missing_committed_ignore(main, names)
        parts = []
        if missing:
            parts.append(
                "add to worktree.copy (script-copied, never Read; --copy replaces the whole list): "
                + ", ".join(missing)
            )
        if unignored:
            parts.append(
                "commit a .gitignore rule on the base branch so the worktree cannot add: "
                + ", ".join(unignored)
            )
        return "; ".join(parts)

    return [("api server command", server_cmd), ("api secrets copy", secrets_copy)]


def register(sub) -> None:
    api_p = sub.add_parser("api", help="API adapter: per-run port-ledgered dev server")
    asub = api_p.add_subparsers(dest="api_cmd", required=True)

    s = asub.add_parser(
        "server",
        help="start/stop/status one run; shutdown (SessionEnd) / gc for multi-server cleanup",
    )
    s.add_argument(
        "action",
        choices=["start", "stop", "status", "shutdown", "gc"],
    )
    s.add_argument(
        "key", nargs="?", default="",
        help="ticket id (required for start/stop/status)",
    )
    s.add_argument(
        "--session", default="",
        help="owner session id (default: HARNESS_API_SESSION or CLAUDE_SESSION_ID)",
    )
    s.set_defaults(fn=cmd_server)

    m = asub.add_parser(
        "migrate",
        help="run [api] migrate in the worktree (local DB only; also runs on server start)",
    )
    m.add_argument("key")
    m.add_argument(
        "--session", default="",
        help="owner session id when claiming ports for {port}/{inspector} (default: env)",
    )
    m.set_defaults(fn=cmd_migrate)

    sd = asub.add_parser(
        "seed",
        help="run [api] seed in the worktree (local fixture DB only; e2e path, not on server start)",
    )
    sd.add_argument("key")
    sd.add_argument(
        "--session", default="",
        help="owner session id when claiming ports for {port}/{inspector} (default: env)",
    )
    sd.set_defaults(fn=cmd_seed)

    cm = asub.add_parser(
        "coverage-map",
        help="select e2e tags from coverage-map.yaml; optionally generate matches for unmapped paths",
    )
    cm.add_argument("key")
    cm.add_argument(
        "--path", action="append", default=[],
        help="repo-relative changed path (repeatable); unioned with --changed-since",
    )
    cm.add_argument(
        "--changed-since", default=None,
        help="git ref for changed paths (default: origin/<repo.base> when --path omitted)",
    )
    cm.add_argument(
        "--generate", action="store_true",
        help="append each unmapped src/migration path to the nearest area in the worktree map",
    )
    cm.add_argument(
        "--include-upstream", action="store_true",
        help="include areas marked upstream: true when selecting tags",
    )
    cm.set_defaults(fn=cmd_coverage_map)

    e2e = asub.add_parser(
        "e2e",
        help="select tags, ensure-dev, seed, then run vitest e2e (local only)",
    )
    e2e.add_argument("key")
    e2e.add_argument(
        "--path", action="append", default=[],
        help="repo-relative changed path (repeatable); unioned with --changed-since",
    )
    e2e.add_argument(
        "--changed-since", default=None,
        help="git ref for changed paths (default: origin/<repo.base> when --path omitted)",
    )
    e2e.add_argument(
        "--include-upstream", action="store_true",
        help="include areas marked upstream: true when selecting tags",
    )
    e2e.add_argument(
        "--include-tags", action="append", default=[],
        help="extra e2e tag to include (repeatable)",
    )
    e2e.add_argument(
        "--spec", default="",
        help="limit vitest to this spec path (relative to the worktree)",
    )
    e2e.add_argument(
        "--output-dir", default="",
        help="junit output directory (default: task/<T>/verify/e2e)",
    )
    e2e.add_argument(
        "--session", default="",
        help="owner session id when starting the server (default: env)",
    )
    e2e.add_argument(
        "--remote", action="store_true",
        help="refused — e2e only targets the local worktree server",
    )
    e2e.set_defaults(fn=cmd_e2e)

    p = asub.add_parser(
        "probe",
        help="live call against the run's localhost (or https) with script-side Bearer; "
        "writes verify/calls/*.json + calls.md (auth redacted)",
    )
    p.add_argument("key")
    p.add_argument(
        "target",
        help="path (/v1/items) expanded to http://127.0.0.1:{port}…, or an explicit URL",
    )
    p.add_argument(
        "--method", default="GET",
        help="HTTP method (default: GET)",
    )
    p.add_argument(
        "--save", default="A1",
        help="calls artifact stem (default: A1 → verify/calls/A1.json)",
    )
    p.add_argument(
        "--bearer-var", default="",
        help="env var holding the Bearer token (default: first set [api] redact_env); never pass the token on argv",
    )
    p.add_argument(
        "--schema", default="",
        help="JSON Schema file (worktree-relative or absolute) to validate the response body "
        "(shape items; stdlib subset — type/required/properties/items/enum/additionalProperties/$ref)",
    )
    p.add_argument(
        "--negatives", action="store_true",
        help="after the positive call, run auth/validation companion probes when the diff "
        "touches those areas (deep-dive §8.4); saves <save>-noauth / <save>-bad",
    )
    p.add_argument(
        "--path", action="append", default=[],
        help="with --negatives: repo-relative changed path (repeatable); unioned with "
        "--changed-since",
    )
    p.add_argument(
        "--changed-since", default=None,
        help="with --negatives: git ref for changed paths (default: origin/<repo.base> when "
        "no --path)",
    )
    p.set_defaults(fn=cmd_probe)

    c = asub.add_parser(
        "contract-diff",
        help="diff the run's localhost OpenAPI against a base spec or generated base-ref file",
    )
    c.add_argument("key")
    c.add_argument("--base", default="", help="base OpenAPI URL or file path")
    c.add_argument(
        "--generated", action="store_true",
        help="load base OpenAPI JSON from the base git ref (openapi.json / swagger.json)",
    )
    c.add_argument(
        "--base-ref", default="",
        help="git ref for --generated / --attribute (default: origin/<repo.base>)",
    )
    c.add_argument(
        "--attribute", action="store_true",
        help="with --base: also diff --generated and keep only findings present in both "
        "(prod-only drift → notes.txt)",
    )
    c.set_defaults(fn=cmd_contract_diff)


def end_session(main: Path, session: str) -> list[str]:
    """Adapter hook: stop the servers this Claude session started."""
    session = session or owner_session()
    if not session:
        return []
    os.chdir(main)  # shutdown and gc find the repo from the working folder
    return shutdown_session(main, session)


def calls_remote_server(tokens: list[str]) -> str:
    """Guard rule: `harness api … https://…` reaches production, whichever adapter the repo uses."""
    if (any(basename(t) == "harness.py" for t in tokens[:2]) and "api" in tokens
            and any("://" in t and not LOCAL_URL.match(t.split("=", 1)[-1]) for t in tokens)):
        return "`harness api` against a remote server"
    return ""


_START = "harness.py api server start <T>"
ADAPTER = Adapter(
    name="api",
    detect=detect,
    count_tests=generic.count_tests,
    markers=api_markers,
    probe_suggestion=PROBE_SUGGESTION,
    bootstrap_worktree_copy=bootstrap_worktree_copy,
    seal_secret_excludes=seal_secret_excludes,
    doctor_checks=doctor_checks,
    excludes=(".harness-dev.log", ".harness-port", ".harness/ports.ledger", ".harness/ports.ledger.lock"),
    register=register,
    slots=(Slot("{port}", "api_port", _START, trial=False), Slot("{inspector}", "api_inspector", _START, trial=False)),
    cleanup=cleanup,
    session_end=end_session,
    failure_class=generic.failure_class,
    selected_tests=selected_tests,
    redact=redact,
    secret_values=secret_values,
    gates=GATES,
    gate_files=dict.fromkeys(("verify/contract/breaking.txt", "verify/contract/build.txt"),
                             "`harness api contract-diff {key}`"),
    guard=GuardRules(calls_out=calls_remote_server),
    serves=serves,
    server=server,
    check_method=check_method,
)
