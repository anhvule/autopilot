"""The repo-reality checker. Shared by the ready-marker trigger and `harness init`.

A ticket contract carries a `## Repo reality` table. Each row names a type, screen or module
and maps it to a `file:line` that exists at the target repo's base, or to
`MISSING — prerequisite: <ticket>`. This module only reads git. It never calls a model.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

_HEADING = re.compile(r"^##\s+(.+?)\s*$")
_SEPARATOR = re.compile(r"^\|\s*:?-{2,}")
_MISSING = re.compile(
    r"^MISSING\s*[—–-]\s*prerequisite:\s*([A-Za-z][A-Za-z0-9]*-\d+)\s*$",
    re.IGNORECASE,
)
_FILE = re.compile(r"^(.+):(\d+)$")
_BASE = re.compile(r'(?m)^base\s*=\s*"([^"]+)"')
_REPO_TABLE = re.compile(r"(?ms)^\[repo\]\s*\n(.*?)(?=^\[|\Z)")


def section_body(text: str, title: str) -> str | None:
    """The body under `## <title>`, or None when that heading is absent."""
    lines = text.splitlines()
    start = None
    want = title.strip().lower()
    for i, line in enumerate(lines):
        m = _HEADING.match(line)
        if m and m.group(1).split("  ")[0].strip().lower() == want:
            start = i + 1
            break
    if start is None:
        return None
    body = []
    for line in lines[start:]:
        if _HEADING.match(line):
            break
        body.append(line)
    return "\n".join(body).strip()


def table_data(body: str) -> list[list[str]]:
    """Data rows of a markdown table. The header and alignment row are dropped."""
    rows = []
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or _SEPARATOR.match(stripped):
            continue
        rows.append([cell.strip() for cell in stripped.strip("|").split("|")])
    return rows[1:] if rows else []


def configured_base(repo: Path) -> str:
    """The `[repo] base` branch, or `main` when the checkout has no harness config."""
    path = repo / ".harness" / "config.toml"
    if not path.is_file():
        return "main"
    block = _REPO_TABLE.search(path.read_text())
    found = _BASE.search(block.group(1) if block else path.read_text())
    return found.group(1) if found else "main"


def resolve_ref(repo: Path, base: str) -> str | None:
    """`origin/<base>` when that ref exists, otherwise the local branch. None when neither does."""
    if not repo.exists():
        return None
    for ref in (f"origin/{base}", base):
        p = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
            capture_output=True, text=True,
        )
        if p.returncode == 0:
            return ref
    return None


def _safe_rel(path: str) -> bool:
    if not path or path.startswith(("/", "\\")):
        return False
    return ".." not in Path(path).parts and not Path(path).is_absolute()


def line_at_base(repo: Path, ref: str, rel: str, line: int) -> bool:
    """True when `rel` at `ref` has at least `line` lines (1-based)."""
    if line < 1 or not _safe_rel(rel):
        return False
    p = subprocess.run(["git", "-C", str(repo), "show", f"{ref}:{rel}"], capture_output=True)
    if p.returncode != 0:
        return False
    data = p.stdout
    if not data:
        return False
    count = data.count(b"\n") + (0 if data.endswith(b"\n") else 1)
    return line <= count


def reality_problems(text: str, repo: Path | None = None, *, ref: str | None = None) -> list[str]:
    """Problems with `## Repo reality`. An empty list means the table may be accepted.

    `ref` is the base commit to read (`origin/main` after a fetch). When it is omitted, the
    checkout's configured base is used. A file that exists only in the working tree does not count.
    """
    body = section_body(text, "repo reality")
    rows = table_data(body) if body is not None else []
    if not rows:
        return ["no ## Repo reality table"]
    checkout = Path(repo) if repo is not None else None
    problems: list[str] = []
    files: list[tuple[str, str, int]] = []
    for i, row in enumerate(rows, 1):
        name = (row[0] if row else "").strip() or f"row {i}"
        where = row[1].strip() if len(row) > 1 else ""
        if _MISSING.match(where):
            continue
        if where.upper().startswith("MISSING"):
            problems.append(f"{name} is MISSING without a prerequisite")
            continue
        found = _FILE.match(where)
        if not found or not _safe_rel(found.group(1)):
            problems.append(f"{name} is not a file:line or MISSING — prerequisite")
            continue
        files.append((name, found.group(1), int(found.group(2))))
    if not files:
        return problems
    if ref is None and checkout is not None:
        ref = resolve_ref(checkout, configured_base(checkout))
    for name, path, line in files:
        if checkout is None or ref is None or not line_at_base(checkout, ref, path, line):
            problems.append(f"{name} is not at base ({path}:{line})")
    return problems


def upsert_repo_reality(text: str, table: str) -> str:
    """Insert or replace `## Repo reality` with the cold reader's table."""
    body = table.strip()
    body_lines = body.splitlines()
    if body_lines:
        heading = _HEADING.match(body_lines[0])
        if heading and heading.group(1).split("  ")[0].strip().lower() == "repo reality":
            body = "\n".join(body_lines[1:]).strip()
    block = ["## Repo reality", *body.splitlines()]
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        m = _HEADING.match(line)
        if m and m.group(1).split("  ")[0].strip().lower() == "repo reality":
            start = i
            break
    if start is None:
        base = text
        if base and not base.endswith("\n"):
            base += "\n"
        if base and not base.endswith("\n\n"):
            base += "\n"
        return base + "\n".join(block) + "\n"
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if _HEADING.match(lines[j]):
            end = j
            break
    new = lines[:start] + block
    if end < len(lines):
        if new[-1] != "":
            new.append("")
        new.extend(lines[end:])
    return "\n".join(new).rstrip() + "\n"
