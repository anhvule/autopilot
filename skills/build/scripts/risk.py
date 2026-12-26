"""The PR body's `## Risk` section: the Lane, the intent's risk areas, and the Review depth.

The depth is computed here from state the run already has, so the run copies it and cannot soften it.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import core
import diagnosis
import verify_index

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
    "**/Dockerfile*",
    "**/*.Dockerfile",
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


def areas(intent: Path) -> list[str]:
    """The names on the intent's `Risk areas:` line, without `none`."""
    if not intent.is_file():
        return []
    names, _ = core.listed_areas(intent.read_text())
    return [name for name in names or [] if name != "none"]


def depth(state: dict, named: list[str], sensitive: list[str] | None = None, attested: bool = False) -> str:
    """The first row that applies wins. Undo and Size can only raise it.

    Full, escalated or investigate reads the diff. A one-way change, or more than 1,000 counted
    lines, or a rule the run added that would lower the count, reads the diff. A Risk area, a Sensitive path or a
    Run-attested item on a Risk area reads the risky files. Otherwise skim.
    """
    if state.get("lane") != "quick" or diagnosis.investigates(state):
        return DIFF
    counted = int(state.get("size_counted") or 0)
    if (state.get("undo") or "").startswith(ONE_WAY) or counted > LIMIT or size_rules(state):
        return DIFF
    return RISKY_FILES if named or sensitive or attested else SKIM


def clean_undo(text: str) -> str:
    """`revert the PR`, the steps a revert needs, or `one-way — <why>`."""
    text = (text or "").strip()
    if not text:
        raise core.Usage("undo text is empty: say `revert the PR`, the steps, or `one-way — <why>`")
    if text.startswith("one-way"):
        reason = text[len(ONE_WAY):].strip() if text.startswith(ONE_WAY) else ""
        if not reason:
            raise core.Usage("one-way needs a reason: `one-way — <why>`")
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


def remember(r) -> list[str]:
    """The run's Sensitive paths, saved on state so a scorecard still has them after cleanup."""
    paths = sensitive_in(core.changed_files(r), r.config)
    r.set(sensitive_paths=json.dumps(paths))
    return paths


def snapshot(r) -> list[str]:
    """Paths for a scorecard. A missing worktree keeps the paths saved while the diff could be read."""
    try:
        return remember(r)
    except (core.Usage, OSError):
        return saved_paths(r.state())


def risky_files(named: list[str], changed: list[str]) -> list[str]:
    """The changed files of these areas. An area no path speaks for lists every file."""
    found = set()
    for area in named:
        pattern = AREA_PATHS.get(area)
        hits = [p for p in changed if pattern and re.search(pattern, p, re.I)]
        found.update(hits or changed)
    return sorted(found)


def merge_base(r) -> str:
    """Where the changed-file list starts: the merge base with the remote base, else the recorded base."""
    s = r.state()
    since = core.git(r.root, "merge-base", "HEAD", f"{r.config['repo']['remote']}/{s['base']}", check=False)
    return since or s["base_sha"]


@contextlib.contextmanager
def _without_attributes(root: Path):
    """Run git on the repo's objects where no attributes apply: not the worktree's `.gitattributes`,
    not the repo's `info/attributes`, not the user's own file. It is an empty git folder that borrows
    the objects. Yields `g(*args, text=None)`.
    """
    def call(args, **kw) -> str:
        p = subprocess.run(["git", *args], capture_output=True, text=True, errors="surrogateescape", **kw)
        if p.returncode:
            raise core.Usage(f"git {args[0]} failed: {p.stderr.strip()}")
        return p.stdout

    objects = Path(root, call(["rev-parse", "--git-path", "objects"], cwd=root).strip()).resolve()
    kind = call(["rev-parse", "--show-object-format"], cwd=root).strip()
    with tempfile.TemporaryDirectory(prefix="harness-attrs-") as empty:
        call(["init", "--quiet", "--bare", f"--object-format={kind}", empty])
        env = {**os.environ, "GIT_DIR": empty, "GIT_OBJECT_DIRECTORY": str(objects), "GIT_ATTR_NOSYSTEM": "1"}
        for name in ("GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_ATTR_SOURCE"):
            env.pop(name, None)
        yield lambda *args, text=None: call(["-c", "core.attributesFile=/dev/null", *args],
                                            cwd=empty, env=env, input=text)


def _numstat(text: str) -> list[tuple[int, int, str]]:
    """Rows of `--numstat -z`. A binary file, which git prints as `-`, has -1 for both counts."""
    rows = [row.split("\t", 2) for row in text.split("\0") if row.strip()]
    return [(-1, -1, path) if added == "-" else (int(added), int(removed), path) for added, removed, path in rows]


def numstat(r, since: str) -> tuple[list[tuple[int, int, str]], set[str], list[str]]:
    """(added, removed, path) for each file, the generated paths, and the text files the run hid.

    Attributes come from the base commit alone. There, `linguist-generated` leaves a file out of the
    limit, and `-diff` (or `binary`) gives it no lines. The same marks from the run change nothing.
    """
    asked = ("diff", "--numstat", "--no-renames", "--no-ext-diff", "--no-textconv", "-z")
    with _without_attributes(r.root) as g:
        rows = _numstat(g("diff-tree", "-r", *asked[1:], since, r.head()))
        g("read-tree", since)
        paths = "".join(f"{path}\0" for _, _, path in rows)
        fields = g("check-attr", "--cached", "-z", "--stdin", "linguist-generated", "diff", text=paths).split("\0")
    generated, hidden = set(), set()
    for path, name, value in zip(fields[::3], fields[1::3], fields[2::3]):
        if name == "linguist-generated" and value in ("set", "true"):
            generated.add(path)
        elif name == "diff" and value == "unset":
            hidden.add(path)
    unseen = {path for added, _, path in _numstat(core.git(r.root, *asked, since, "HEAD")) if added < 0}
    marked = [path for added, _, path in rows if added >= 0 and path in unseen - hidden]
    return ([(0, 0, path) if added < 0 or path in hidden else (added, removed, path)
             for added, removed, path in rows], generated, marked)


def added_rules(r, since: str) -> list[str]:
    """Each `linguist-generated` rule this run added to a `.gitattributes`, as `<file>: <rule>`."""
    text = core.git(r.root, "diff", "-U0", "--text", "--no-color", "--no-renames", "--no-ext-diff", "--no-textconv",
                    "--src-prefix=a/", "--dst-prefix=b/", since, "HEAD", "--", ":(glob)**/.gitattributes")
    found, where = [], ""
    for line in text.splitlines():
        if line.startswith("+++ "):
            where = line[4:].strip().strip('"').removeprefix("b/")
        elif line.startswith("+") and re.search(r"(?<![\w!-])linguist-generated(?!=false)", line):
            found.append(f"{where}: {' '.join(line[1:].split())}")
    return found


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


def measure(r) -> tuple[int, int, int, int]:
    """Added, removed, file count and counted lines. Saved on state for the scorecard."""
    since = merge_base(r)
    rows, generated, marked = numstat(r, since)
    added = sum(row[0] for row in rows)
    removed = sum(row[1] for row in rows)
    counted = counted_lines(rows, generated)
    r.set(size_added=added, size_removed=removed, size_files=len(rows), size_counted=counted,
          size_rules=json.dumps(added_rules(r, since) + [f"{path} is text, marked as binary" for path in marked]))
    return added, removed, len(rows), counted


def size_rules(state: dict) -> list[str]:
    """What this run added that would have lowered its own count."""
    try:
        return json.loads(state.get("size_rules") or "[]")
    except json.JSONDecodeError:
        return []


def size_line(state: dict) -> str:
    if "size_added" not in state:
        return ""
    return format_size(int(state.get("size_added") or 0), int(state.get("size_removed") or 0),
                       int(state.get("size_files") or 0))


def lines(r) -> list[str]:
    """The lines `## Risk` has to carry, in order."""
    undo = (r.state().get("undo") or "").strip()
    if not undo:
        raise core.Usage('pass --undo "revert the PR", the steps, or "one-way — <why>"')
    named = areas(r.dir / "intent.md")
    paths = remember(r)
    added, removed, files, _counted = measure(r)
    state = r.state()
    vouched = {area for found in verify_index.run_attested(r).values() for area in found["areas"]}
    asked = depth(state, named, paths, bool(vouched))
    out = [f"Lane: {state.get('lane') or 'unset'}", *(f"Risk area: {name}" for name in named),
           f"Review depth: {asked}", f"Undo: {undo}", format_size(added, removed, files),
           *(f"Size rule not used: {rule}" for rule in size_rules(state)),
           *(f"Sensitive path: {path}" for path in paths)]
    if asked == RISKY_FILES:
        listed = sorted(set(risky_files(sorted({*named, *vouched}), core.changed_files(r))) | set(paths))
        out += [f"- {path}" for path in listed]
    return out


def problems(r, body: str) -> list[str]:
    section = core.sections(body).get("risk")
    if section is None:
        return [f"PR body missing `## Risk` (`harness risk {r.key}` prints it)"]
    have = [line.strip() for line in section.splitlines() if line.strip()]
    want = lines(r)
    out = [f"`## Risk` is missing the line `{line}`" for line in want if line not in have]
    for label, pattern in (("Review depth", r"(?i)review depth"), ("Undo", r"(?i)undo\s*:"),
                           ("Size", r"(?i)size\s*:")):
        asked = next(line for line in want if line.startswith(label + ":") or line.startswith(label + ": "))
        out += [f"`## Risk` says `{line}`; the computed line is `{asked}`"
                for line in have if re.search(pattern, line) and line != asked]
    return out


def too_shallow(body: str) -> bool:
    """Whether a PR body asks for less than reading the risky files."""
    asked = re.findall(r"(?im)^\s*Review depth:\s*(.+?)\s*$", core.sections(body).get("risk", ""))
    return not asked or any(line not in (RISKY_FILES, DIFF) for line in asked)


def cmd_risk(a) -> int:
    r = core.Run(a.key).require()
    if a.undo is not None:
        r.set(undo=clean_undo(a.undo))
    elif not (r.state().get("undo") or "").strip():
        raise core.Usage('pass --undo "revert the PR", the steps, or "one-way — <why>"')
    print("\n".join(["## Risk", *lines(r)]))
    return 0


def register(sub) -> None:
    s = sub.add_parser("risk", help="print the `## Risk` section the PR body has to carry")
    s.add_argument("key")
    s.add_argument("--undo", help="revert the PR, the steps a revert needs, or one-way — <why>")
    s.set_defaults(fn=cmd_risk)
