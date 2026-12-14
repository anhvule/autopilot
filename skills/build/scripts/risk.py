"""The PR body's `## Risk` section: the Lane, the intent's risk areas, and the Review depth.

The depth is computed here from state the run already has, so the run copies it and cannot soften it.
`h` is the harness module, passed in the way `learn` takes it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import diagnosis

SKIM, RISKY_FILES, DIFF = "skim", "read the risky files", "read the diff"
LIMIT = 1000
MINUS = "\u2212"
ONE_WAY = "one-way \u2014 "

# Filenames whose lines are printed in Size and left out of the 1,000-line limit.
LOCK_NAMES = frozenset({
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "npm-shrinkwrap.json",
    "gemfile.lock", "poetry.lock", "cargo.lock", "composer.lock", "pipfile.lock",
    "package.resolved", "packages.lock.json", "bun.lock", "bun.lockb",
    "flake.lock", "pubspec.lock",
})

# Changed paths the owner always wants named. A repo's `[review] sensitive` adds to this list.
BUILTIN_SENSITIVE = (
    ".github/workflows/**",
    ".gitlab-ci.yml",
    ".circleci/**",
    "Jenkinsfile",
    "Dockerfile*",
    "**/migrations/**",
    "**/auth/**",
    "**/auth.*",
    "**/login.*",
    "**/Fastfile",
    "**/*.entitlements",
)

# Which changed paths belong to a risk area, by the words in the path.
AREA_PATHS = {
    "transactions": r"transaction|transfer|ledger|payment|(?<![a-z])tx(?![a-z])",
    "auth": r"auth|login|session|permission|oauth|password|credential",
    "persistence": r"migration|schema|model|store|storage|database|persist|(?<![a-z])db(?![a-z])|\.sql$",
    "money": r"money|payment|billing|invoice|price|balance|wallet|currency|amount",
    "security": r"secur|crypto|secret|token|(?<![a-z])key|sign|cert|permission",
}


def areas(h, intent: Path) -> list[str]:
    """The names on the intent's `Risk areas:` line, without `none`."""
    if not intent.is_file():
        return []
    names, _ = h.listed_areas(intent.read_text())
    return [name for name in names or [] if name != "none"]


def depth(state: dict, named: list[str], sensitive: list[str] | None = None) -> str:
    """The first row that applies wins. Undo and Size can only raise it.

    Full, escalated or investigate reads the diff. A one-way change, or more than 1,000 counted
    lines, reads the diff. A Risk area or a Sensitive path reads the risky files. Otherwise skim.
    """
    if state.get("lane") != "quick" or diagnosis.investigates(state):
        return DIFF
    counted = int(state.get("size_counted") or 0)
    if (state.get("undo") or "").startswith(ONE_WAY) or counted > LIMIT:
        return DIFF
    return RISKY_FILES if named or sensitive else SKIM


def clean_undo(text: str, h) -> str:
    """`revert the PR`, the steps a revert needs, or `one-way — <why>`."""
    text = (text or "").strip()
    if not text:
        raise h.Usage("undo text is empty: say `revert the PR`, the steps, or `one-way — <why>`")
    if text.startswith("one-way"):
        reason = text[len(ONE_WAY):].strip() if text.startswith(ONE_WAY) else ""
        if not reason:
            raise h.Usage("one-way needs a reason: `one-way — <why>`")
    return text


def one_way(state: dict) -> bool:
    return (state.get("undo") or "").startswith(ONE_WAY)


def extra_globs(cfg: dict) -> list[str]:
    raw = (cfg.get("review") or {}).get("sensitive") or []
    if isinstance(raw, str):
        raw = [raw]
    return [g for g in raw if str(g).strip()]


def _glob_re(pattern: str) -> re.Pattern:
    """`*` stays inside one path segment. `**` crosses directories, including none."""
    parts, i = ["^"], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            parts.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            parts.append(".*")
            i += 2
        elif pattern[i] == "*":
            parts.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            parts.append("[^/]")
            i += 1
        else:
            parts.append(re.escape(pattern[i]))
            i += 1
    parts.append("$")
    return re.compile("".join(parts))


def glob_match(path: str, pattern: str) -> bool:
    """True when `path` matches `pattern`, without regard to case."""
    return _glob_re(pattern.replace("\\", "/").lower()).fullmatch(path.replace("\\", "/").lower()) is not None


def sensitive_in(changed: list[str], cfg: dict) -> list[str]:
    """Changed paths that match a built-in Sensitive glob or one the repo added. Built-ins always apply."""
    patterns = (*BUILTIN_SENSITIVE, *extra_globs(cfg))
    return [path for path in changed if any(glob_match(path, pattern) for pattern in patterns)]


def unmatched_globs(tracked: list[str], cfg: dict) -> list[str]:
    """Repo globs that match no tracked file. Built-ins are not warned about: most repos lack them."""
    return [pattern for pattern in extra_globs(cfg) if not any(glob_match(path, pattern) for path in tracked)]


def saved_paths(state: dict) -> list[str]:
    raw = (state.get("sensitive_paths") or "").strip()
    if not raw:
        return []
    if raw.startswith("["):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return []
        return [path for path in data if isinstance(path, str)]
    return [path for path in raw.split(",") if path]


def remember(h, r) -> list[str]:
    """The run's Sensitive paths, saved on state so a scorecard still has them after cleanup."""
    paths = sensitive_in(h.changed_files(r), r.config)
    r.set(sensitive_paths=json.dumps(paths))
    return paths


def snapshot(h, r) -> list[str]:
    """Paths for a scorecard. A missing worktree keeps the paths saved while the diff could be read."""
    try:
        return remember(h, r)
    except (h.Usage, OSError):
        return saved_paths(r.state())


def risky_files(named: list[str], changed: list[str]) -> list[str]:
    """The changed files of these areas. An area no path speaks for lists every file."""
    found = set()
    for area in named:
        pattern = AREA_PATHS.get(area)
        hits = [p for p in changed if pattern and re.search(pattern, p, re.I)]
        found.update(hits or changed)
    return sorted(found)


def numstat(h, r) -> list[tuple[int, int, str]]:
    """Added lines, removed lines and path, from the same merge base as the changed-file list."""
    s = r.state()
    since = h.git(r.root, "merge-base", "HEAD", f"{r.config['repo']['remote']}/{s['base']}", check=False)
    text = h.git(r.root, "diff", "--numstat", "--no-renames", since or s["base_sha"], "HEAD")
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        added, removed, path = line.split("\t", 2)
        rows.append((0 if added == "-" else int(added), 0 if removed == "-" else int(removed), path))
    return rows


def generated_paths(h, r, paths: list[str]) -> set[str]:
    """Paths marked `linguist-generated` in the worktree. They stay in the Size line."""
    if not paths:
        return set()
    text = h.git(r.root, "check-attr", "linguist-generated", "--", *paths, check=False)
    marker = ": linguist-generated: "
    return {line.split(marker, 1)[0] for line in text.splitlines() if marker in line and line.endswith("true")}


def counted_lines(rows: list[tuple[int, int, str]], generated: set[str]) -> int:
    """Lines toward the 1,000 limit. Lock files and generated files are left out."""
    total = 0
    for added, removed, path in rows:
        if Path(path).name.lower() in LOCK_NAMES or path in generated:
            continue
        total += added + removed
    return total


def format_size(added: int, removed: int, files: int) -> str:
    noun = "file" if files == 1 else "files"
    return f"Size: +{added} {MINUS}{removed}, {files} {noun}"


def measure(h, r) -> tuple[int, int, int, int]:
    """Added, removed, file count and counted lines. Saved on state for the scorecard."""
    rows = numstat(h, r)
    added = sum(row[0] for row in rows)
    removed = sum(row[1] for row in rows)
    generated = generated_paths(h, r, [row[2] for row in rows])
    counted = counted_lines(rows, generated)
    r.set(size_added=added, size_removed=removed, size_files=len(rows), size_counted=counted)
    return added, removed, len(rows), counted


def size_line(state: dict) -> str:
    if "size_added" not in state:
        return ""
    return format_size(int(state.get("size_added") or 0), int(state.get("size_removed") or 0),
                       int(state.get("size_files") or 0))


def lines(h, r) -> list[str]:
    """The lines `## Risk` has to carry, in order."""
    undo = (r.state().get("undo") or "").strip()
    if not undo:
        raise h.Usage('pass --undo "revert the PR", the steps, or "one-way — <why>"')
    named = areas(h, r.dir / "intent.md")
    paths = remember(h, r)
    added, removed, files, _counted = measure(h, r)
    state = r.state()
    asked = depth(state, named, paths)
    out = [f"Lane: {state.get('lane') or 'unset'}", *(f"Risk area: {name}" for name in named),
           f"Review depth: {asked}", f"Undo: {undo}", format_size(added, removed, files),
           *(f"Sensitive path: {path}" for path in paths)]
    if asked == RISKY_FILES:
        listed = sorted(set(risky_files(named, h.changed_files(r))) | set(paths))
        out += [f"- {path}" for path in listed]
    return out


def problems(h, r, body: str) -> list[str]:
    section = h.sections(body).get("risk")
    if section is None:
        return [f"PR body missing `## Risk` (`harness risk {r.key}` prints it)"]
    have = [line.strip() for line in section.splitlines() if line.strip()]
    want = lines(h, r)
    out = [f"`## Risk` is missing the line `{line}`" for line in want if line not in have]
    for label, pattern in (("Review depth", r"(?i)review depth"), ("Undo", r"(?i)undo\s*:"),
                           ("Size", r"(?i)size\s*:")):
        asked = next(line for line in want if line.startswith(label + ":") or line.startswith(label + ": "))
        out += [f"`## Risk` says `{line}`; the computed line is `{asked}`"
                for line in have if re.search(pattern, line) and line != asked]
    return out


def cmd_risk(a, h) -> int:
    r = h.Run(a.key).require()
    if a.undo is not None:
        r.set(undo=clean_undo(a.undo, h))
    elif not (r.state().get("undo") or "").strip():
        raise h.Usage('pass --undo "revert the PR", the steps, or "one-way — <why>"')
    print("\n".join(["## Risk", *lines(h, r)]))
    return 0


def register(sub, h) -> None:
    s = sub.add_parser("risk", help="print the `## Risk` section the PR body has to carry")
    s.add_argument("key")
    s.add_argument("--undo", help="revert the PR, the steps a revert needs, or one-way — <why>")
    s.set_defaults(fn=lambda a: cmd_risk(a, h))
