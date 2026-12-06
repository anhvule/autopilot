"""The repo-reality checker. Shared by the ready-marker trigger and `harness init`.

A ticket contract carries a `## Repo reality` table. Each row names a type, screen or module
and maps it to a `file:line` that exists at the target repo's base, or to
`MISSING — prerequisite: <ticket>`. This module only reads git. It never calls a model.
"""
from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

_HEADING = re.compile(r"^##\s+(.+?)\s*$")
_SEPARATOR = re.compile(r"^\|\s*:?-{2,}")
_MISSING = re.compile(
    r"^MISSING\s*[—–-]\s*prerequisite:\s*([A-Za-z][A-Za-z0-9]*-\d+)\s*$",
    re.IGNORECASE,
)
_FILE = re.compile(r"^(.+):(\d+)$")


def _in_fence(lines: list[str]) -> list[bool]:
    """True for lines inside a markdown fence, and for the fence markers themselves."""
    inside = False
    flags = []
    for line in lines:
        if line.strip().startswith("```"):
            flags.append(True)
            inside = not inside
        else:
            flags.append(inside)
    return flags


def _heading_index(lines: list[str], title: str) -> int | None:
    """The first `## <title>` that is not inside a fence."""
    want = title.strip().lower()
    fenced = _in_fence(lines)
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        m = _HEADING.match(line)
        if m and m.group(1).split("  ")[0].strip().lower() == want:
            return i
    return None


def section_body(text: str, title: str) -> str | None:
    """The body under `## <title>`, or None when that heading is absent.

    A heading inside a fenced example is not the contract's table.
    """
    lines = text.splitlines()
    start = _heading_index(lines, title)
    if start is None:
        return None
    fenced = _in_fence(lines)
    body = []
    for i in range(start + 1, len(lines)):
        if not fenced[i] and _HEADING.match(lines[i]):
            break
        body.append(lines[i])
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


def repo_tracking(repo: Path) -> tuple[str, str]:
    """`(remote, base)` from `[repo]` in `.harness/config.toml`, else `origin` and `main`."""
    path = repo / ".harness" / "config.toml"
    if not path.is_file():
        return "origin", "main"
    try:
        with path.open("rb") as f:
            row = tomllib.load(f).get("repo") or {}
    except tomllib.TOMLDecodeError:
        return "origin", "main"
    remote = str(row.get("remote") or "origin")
    base = str(row.get("base") or "main")
    return remote, base


def _rev_ok(repo: Path, ref: str) -> bool:
    p = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
        capture_output=True, text=True,
    )
    return p.returncode == 0


def prepare_base(repo: Path, *, fetch: bool = False) -> tuple[str | None, str | None]:
    """`(ref, problem)`. A configured remote's base is the only ref used, never the local branch.

    `fetch` updates that remote ref first. A repo with no remote falls back to the local branch.
    """
    repo = Path(repo)
    if not repo.exists():
        return None, "target repo is not a checkout"
    remote, base = repo_tracking(repo)
    url = subprocess.run(
        ["git", "-C", str(repo), "remote", "get-url", remote],
        capture_output=True, text=True,
    )
    if url.returncode == 0:
        ref = f"{remote}/{base}"
        if fetch:
            fetched = subprocess.run(
                ["git", "-C", str(repo), "fetch", "--quiet", remote, base],
                capture_output=True, text=True,
            )
            if fetched.returncode != 0:
                detail = (fetched.stderr or fetched.stdout).strip() or "fetch failed"
                return None, f"cannot fetch {remote} {base}: {detail}"
        if _rev_ok(repo, ref):
            return ref, None
        return None, f"base ref {ref} is not available"
    if _rev_ok(repo, base):
        return base, None
    return None, f"base ref {base} is not available"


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


def _classify(text: str) -> tuple[list[str], list[tuple[str, str, int]]]:
    """Structural problems, and the file:line rows still to read at base."""
    body = section_body(text, "repo reality")
    rows = table_data(body) if body is not None else []
    if not rows:
        return ["no ## Repo reality table"], []
    problems: list[str] = []
    files: list[tuple[str, str, int]] = []
    for i, row in enumerate(rows, 1):
        name = (row[0] if row else "").strip() or f"row {i}"
        where = row[1].strip() if len(row) > 1 else ""
        if _MISSING.match(where):
            continue
        found = _FILE.match(where)
        if found and _safe_rel(found.group(1)):
            files.append((name, found.group(1), int(found.group(2))))
            continue
        if where.upper().startswith("MISSING"):
            problems.append(f"{name} is MISSING without a prerequisite")
            continue
        problems.append(f"{name} is not a file:line or MISSING — prerequisite")
    return problems, files


def has_file_rows(text: str) -> bool:
    return bool(_classify(text)[1])


def reality_problems(
    text: str,
    repo: Path | None = None,
    *,
    ref: str | None = None,
    ref_problem: str | None = None,
    files: bool = True,
) -> list[str]:
    """Problems with `## Repo reality`. An empty list means the table may be accepted.

    `ref` is the base commit to read (`upstream/main` after a fetch). A file that exists only in
    the working tree, or only on a local commit that was not pushed, does not count. `files=False`
    checks the table's shape and stops before any git read.
    """
    problems, file_rows = _classify(text)
    if not files or not file_rows:
        return problems
    if repo is None:
        problems.append("file:line rows need a target repo")
        return problems
    checkout = Path(repo)
    if ref is None and ref_problem is None:
        ref, ref_problem = prepare_base(checkout, fetch=False)
    if ref is None:
        problems.append(ref_problem or "base ref is not available")
        return problems
    for name, path, line in file_rows:
        if not line_at_base(checkout, ref, path, line):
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
    start = _heading_index(lines, "repo reality")
    if start is None:
        base = text
        if base and not base.endswith("\n"):
            base += "\n"
        if base and not base.endswith("\n\n"):
            base += "\n"
        return base + "\n".join(block) + "\n"
    end = len(lines)
    fenced = _in_fence(lines)
    for j in range(start + 1, len(lines)):
        if not fenced[j] and _HEADING.match(lines[j]):
            end = j
            break
    new = lines[:start] + block
    if end < len(lines):
        if new[-1] != "":
            new.append("")
        new.extend(lines[end:])
    return "\n".join(new).rstrip() + "\n"
