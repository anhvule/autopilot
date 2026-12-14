"""The PR body's `## Risk` section: the Lane, the intent's risk areas, and the Review depth.

The depth is computed here from state the run already has, so the run copies it and cannot soften it.
`h` is the harness module, passed in the way `learn` takes it.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath

import diagnosis

SKIM, RISKY_FILES, DIFF = "skim", "read the risky files", "read the diff"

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
    """Only a run the consequence test put in the quick lane may ask for less than the whole diff.

    A Sensitive path raises a quick run to `read the risky files`. It never lowers the depth.
    """
    if state.get("lane") != "quick" or diagnosis.investigates(state):
        return DIFF
    return RISKY_FILES if named or sensitive else SKIM


def extra_globs(cfg: dict) -> list[str]:
    raw = (cfg.get("review") or {}).get("sensitive") or []
    if isinstance(raw, str):
        raw = [raw]
    return [g for g in raw if str(g).strip()]


def glob_match(path: str, pattern: str) -> bool:
    """True when `path` matches `pattern`, without regard to case. `**` crosses directories."""
    return PurePosixPath(path.replace("\\", "/").lower()).full_match(pattern.replace("\\", "/").lower())


def sensitive_in(changed: list[str], cfg: dict) -> list[str]:
    """Changed paths that match a built-in Sensitive glob or one the repo added. Built-ins always apply."""
    patterns = (*BUILTIN_SENSITIVE, *extra_globs(cfg))
    return [path for path in changed if any(glob_match(path, pattern) for pattern in patterns)]


def unmatched_globs(tracked: list[str], cfg: dict) -> list[str]:
    """Repo globs that match no tracked file. Built-ins are not warned about: most repos lack them."""
    return [pattern for pattern in extra_globs(cfg) if not any(glob_match(path, pattern) for path in tracked)]


def saved_paths(state: dict) -> list[str]:
    return [path for path in (state.get("sensitive_paths") or "").split(",") if path]


def snapshot(h, r) -> list[str]:
    """The run's Sensitive paths, saved on state so a scorecard still has them after cleanup."""
    try:
        paths = sensitive_in(h.changed_files(r), r.config)
    except (h.Usage, OSError):
        return saved_paths(r.state())
    r.set(sensitive_paths=",".join(paths))
    return paths


def risky_files(named: list[str], changed: list[str]) -> list[str]:
    """The changed files of these areas. An area no path speaks for lists every file."""
    found = set()
    for area in named:
        pattern = AREA_PATHS.get(area)
        hits = [p for p in changed if pattern and re.search(pattern, p, re.I)]
        found.update(hits or changed)
    return sorted(found)


def lines(h, r) -> list[str]:
    """The lines `## Risk` has to carry, in order."""
    state, named = r.state(), areas(h, r.dir / "intent.md")
    paths = snapshot(h, r)
    asked = depth(state, named, paths)
    out = [f"Lane: {state.get('lane') or 'unset'}", *(f"Risk area: {name}" for name in named),
           f"Review depth: {asked}", *(f"Sensitive path: {path}" for path in paths)]
    if asked == RISKY_FILES:
        try:
            changed = h.changed_files(r)
        except (h.Usage, OSError):
            changed = list(paths)
        listed = sorted(set(risky_files(named, changed)) | set(paths))
        out += [f"- {path}" for path in listed]
    return out


def problems(h, r, body: str) -> list[str]:
    section = h.sections(body).get("risk")
    if section is None:
        return [f"PR body missing `## Risk` (`harness risk {r.key}` prints it)"]
    have = [line.strip() for line in section.splitlines() if line.strip()]
    want = lines(h, r)
    out = [f"`## Risk` is missing the line `{line}`" for line in want if line not in have]
    asked = next(line for line in want if line.startswith("Review depth:"))
    out += [f"`## Risk` says `{line}`; the computed line is `{asked}`"
            for line in have if re.search(r"(?i)review depth", line) and line != asked]
    return out


def cmd_risk(a, h) -> int:
    r = h.Run(a.key).require()
    print("\n".join(["## Risk", *lines(h, r)]))
    return 0


def register(sub, h) -> None:
    s = sub.add_parser("risk", help="print the `## Risk` section the PR body has to carry")
    s.add_argument("key")
    s.set_defaults(fn=lambda a: cmd_risk(a, h))
