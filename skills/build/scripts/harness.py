#!/usr/bin/env python3
"""harness: run-state and checkers for one-ticket build runs.

Every rule that matters is a subcommand that exits non-zero when the rule is broken.
Run `harness.py <command> --help` for arguments.

Exit codes: 0 ok · 1 rule failed · 2 usage or environment error · 3 waiting on a question.
"""
from __future__ import annotations


def _reexec_py311():
    """Re-exec under Python 3.11+ before any 3.11-only import. ADR 0004."""
    import sys
    if sys.version_info >= (3, 11):
        return
    import os
    folder = os.path.dirname(os.path.abspath(__file__))
    for _ in range(6):
        finder = os.path.join(folder, "hooks", "py311.py")
        if os.path.isfile(finder):
            import importlib.util
            spec = importlib.util.spec_from_file_location("_harness_py311", finder)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.reexec()
            return
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    sys.stderr.write("Python 3.11+ launcher missing from this plugin\n")
    raise SystemExit(2)


_reexec_py311()

import argparse
import contextlib
import datetime as dt
import fcntl
import fnmatch
import hashlib
import importlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))  # adapters/ package
import diagnosis  # noqa: E402
import flaky  # noqa: E402
import forward_port  # noqa: E402
import hotfix  # noqa: E402
import probes  # noqa: E402
import reality
import review_eval  # noqa: E402
import review_rounds  # noqa: E402
import risk  # noqa: E402
TICKET_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[0-9]+$")
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+){0,3}$")
METHODS = {"static", "unit", "e2e", "api", "sim", "mock", "tx", "device"}
RISK_AREAS = ("transactions", "auth", "persistence", "money", "security")
RISK_AREA_LINE = re.compile(r"(?m)^Risk areas:\s*(.*)$")
CMD_METHODS = {"unit", "e2e", "api"}          # a pass is recorded only by running the command
EVIDENCE_METHODS = {"sim", "mock", "tx", "device"}  # a pass needs an evidence file
SEVERITIES = ("P1", "P2", "P3")
NEEDS_TAGS = ("[device]", "[product]", "[approval]", "[risk]")
NOTHING_LINE = "Nothing needs you. Good to ship."
ACTIVE_STATUSES = {"intake", "work"}
EXCLUDES = ("task/", ".worktrees/", ".harness-dev.log", ".harness-port", ".harness/simulator-pin.json",
            ".harness/doctor/")
SECRET_GLOBS = [".env", ".env.*", ".dev.vars", ".dev.vars.*", "*.pem", "*.key", "*.p12", "*.pfx",
                "*.keystore", "*.jks", "id_rsa*", "id_ed25519*", "*.secrets", "secrets.*"]
SECRET_OK = {".env.example", ".env.sample", ".env.template", ".dev.vars.example"}


def is_secret(path: str, extra: list[str] = ()) -> bool:
    name = Path(path).name
    return name not in SECRET_OK and any(fnmatch.fnmatch(name, g) for g in [*SECRET_GLOBS, *extra])

DEFAULT_CONFIG = {
    "repo": {"base": "main", "branch_prefix": "harness/", "remote": "origin"},
    "adapter": {"name": "generic"},
    "commands": {"setup": "", "typecheck": "", "lint": "", "test": "", "tests_ran_regex": ""},
    "worktree": {"copy": []},
    "lane": {"full_if": ["public-schema", "migration", "auth", "keys", "value-transfer", "user-data"]},
    "done": {"extra": []},
    "hub": {"tasks_dir": ""},
    "secrets": {"patterns": []},
    "review": {"sensitive": []},
    "release": {"deployed_ref_cmd": "", "branch_template": ""},
    "probes": {},
    "investigate": {"max_probes": 15, "token_budget": 150000},
}

# Words in a contract's goal or acceptance that force the full lane on their own.
CONSEQUENCE_WORDS = {
    "migration": "migration", "schema": "public-schema", "openapi": "public-schema",
    "auth": "auth", "login": "auth", "permission": "auth", "token": "keys", "api key": "keys",
    "secret": "keys", "signing": "keys", "payment": "value-transfer", "transfer": "value-transfer",
    "withdraw": "value-transfer", "deposit": "value-transfer", "balance": "value-transfer",
    "money": "value-transfer", "kyc": "user-data", "personal data": "user-data", "pii": "user-data",
    "cache user": "user-data",
}


REJECTION_REASONS = ("wrong", "intentional", "not-worth-it")


class Fail(Exception):
    """A rule failed (exit 1)."""


class Usage(Exception):
    """Bad arguments or environment (exit 2)."""


# ---------------------------------------------------------------- git and paths

def run(cmd: list[str], cwd: Path | str | None = None, check: bool = False) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise Usage(f"{' '.join(cmd)} failed: {p.stderr.strip() or p.stdout.strip()}")
    return p


def git(cwd: Path, *args: str, check: bool = True) -> str:
    return run(["git", "-C", str(cwd), *args], check=check).stdout.strip()


def main_root(start: Path | None = None) -> Path:
    """The main checkout. Derived from --git-common-dir: --show-toplevel returns a worktree."""
    start = start or Path.cwd()
    p = run(["git", "-C", str(start), "rev-parse", "--path-format=absolute", "--git-common-dir"])
    if p.returncode != 0:
        raise Usage(f"not inside a git repo: {start}")
    return Path(p.stdout.strip()).parent


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def gh_cmd() -> list[str]:
    return shlex.split(os.environ.get("HARNESS_GH", "gh"))


def gh(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return run([*gh_cmd(), *args], cwd=cwd)


def load_config(main: Path) -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    path = main / ".harness" / "config.toml"
    if path.exists():
        with path.open("rb") as f:
            for section, values in tomllib.load(f).items():
                cfg.setdefault(section, {}).update(values)
    return cfg


def harness_version() -> str:
    """Protocol version + a hash over executable behavior (scripts, skills, agents, hooks)."""
    h = hashlib.sha256()
    for sub in ("skills", "agents", "hooks"):
        for f in sorted((PLUGIN_ROOT / sub).rglob("*")):
            if f.is_file() and f.suffix in {".py", ".md", ".json"} and "test" not in f.name:
                h.update(f.read_bytes())
    manifest = PLUGIN_ROOT / ".claude-plugin" / "plugin.json"
    version = json.loads(manifest.read_text()).get("version", "0") if manifest.exists() else "0"
    return f"{version}+{h.hexdigest()[:10]}"


# ---------------------------------------------------------------- run folder and state

class Run:
    def __init__(self, key: str, start: Path | None = None):
        self.key = key
        self.main = main_root(start)
        self.dir = self.main / "task" / key
        self.config = load_config(self.main)

    @property
    def state_path(self) -> Path:
        return self.dir / "state.yaml"

    def exists(self) -> bool:
        return self.state_path.exists()

    def require(self) -> "Run":
        if not self.exists():
            raise Usage(f"no run folder for {self.key}: run `harness.py init {self.key}` first")
        return self

    def state(self) -> dict:
        return read_flat(self.state_path) if self.exists() else {}

    def set(self, **values) -> None:
        s = self.state()
        s.update({k: ("" if v is None else str(v)) for k, v in values.items()})
        write_flat(self.state_path, s)

    @property
    def root(self) -> Path:
        wt = self.state().get("worktree")
        if not wt:
            raise Usage(f"{self.key} has no worktree in state.yaml")
        return Path(wt)

    def head(self) -> str:
        return git(self.root, "rev-parse", "HEAD")

    def dirty(self) -> list[str]:
        out = git(self.root, "status", "--porcelain")
        return [l for l in out.splitlines() if l.strip()]

    def build_id(self) -> str:
        """Fingerprint of the built tree, plus adapter inputs when the adapter provides them.

        A clean tree is ``HEAD^{tree}``. A dirty tree is hashed through a temporary index,
        so the same files match whether or not they have been committed. There is no path
        ignore list. Adapters without ``fingerprint_extra(run)`` get that tree hash unchanged.
        """
        cached = getattr(self, "_cached_build_id", None)
        if cached is not None:
            return cached
        tree = self._tree_hash()
        extra = self._fingerprint_extra()
        if not extra:
            result = tree
        else:
            result = hashlib.sha256(f"{tree}\0{extra}".encode()).hexdigest()
        self._cached_build_id = result
        return result

    def _tree_hash(self) -> str:
        if not self.dirty():
            return git(self.root, "rev-parse", "HEAD^{tree}")
        # Outside the worktree, so a TMPDIR inside it cannot be hashed into itself.
        index_dir = self.dir / "logs"
        index_dir.mkdir(parents=True, exist_ok=True)
        fd, index = tempfile.mkstemp(prefix="index-", dir=index_dir)
        os.close(fd)
        os.unlink(index)
        env = os.environ.copy()
        env["GIT_INDEX_FILE"] = index
        try:
            def g(*args: str) -> str:
                p = subprocess.run(["git", "-C", str(self.root), *args], env=env,
                                   capture_output=True, text=True)
                if p.returncode != 0:
                    raise Usage(f"git {' '.join(args)} failed: {p.stderr.strip() or p.stdout.strip()}")
                return p.stdout.strip()

            g("read-tree", "HEAD")
            # Repo excludes only (info/exclude, gitignore). A private ignore list
            # would let a stale proof survive; these are the rules a commit uses.
            g("add", "-A")
            return g("write-tree")
        finally:
            for path in (index, index + ".lock"):
                try:
                    os.unlink(path)
                except OSError:
                    pass

    def _fingerprint_extra(self) -> str:
        fn = getattr(adapter(self), "fingerprint_extra", None)
        if not callable(fn):
            return ""
        extra = fn(self)
        return "" if extra is None else str(extra)

    def contract(self) -> dict | None:
        path = self.state().get("contract")
        return parse_contract(Path(path).read_text()) if path and Path(path).exists() else None

    def journal(self, kind: str, text: str) -> None:
        with (self.dir / "journal.md").open("a") as f:
            f.write(f"- {now()} **{kind}** {text}\n")


def parse_flat(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#") and ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def read_flat(path: Path) -> dict:
    return parse_flat(path.read_text())


def write_flat(path: Path, values: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(f"{k}: {v}\n" for k, v in values.items()))
    os.replace(tmp, path)


def active_runs(main: Path) -> list[dict]:
    runs = []
    for sp in sorted((main / "task").glob("*/state.yaml")):
        s = read_flat(sp)
        if s.get("status") in ACTIVE_STATUSES:
            runs.append(s)
    return runs


# ---------------------------------------------------------------- contract and intent parsing

def sections(text: str) -> dict[str, str]:
    out, name, buf = {}, None, []
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if name is not None:
                out[name] = "\n".join(buf).strip()
            name, buf = m.group(1).split("  ")[0].strip().lower(), []
        elif name is not None:
            buf.append(line)
    if name is not None:
        out[name] = "\n".join(buf).strip()
    return out


def parse_contract(text: str) -> dict:
    sec = sections(text)
    acceptance = [m.group(2).strip() for m in
                  (re.match(r"^\s*(\d+)[.)]\s+(.*)", l) for l in sec.get("acceptance", "").splitlines()) if m]
    touches = re.findall(r"`([^`]+)`", sec.get("touches", "")) or [
        l.lstrip("-* ").strip() for l in sec.get("touches", "").splitlines() if l.strip().startswith(("-", "*"))]
    return {"sections": sec, "goal": sec.get("goal", ""), "acceptance": acceptance,
            "open": sec.get("open", ""), "touches": touches, "text": text}


_SECTION_BULLET = re.compile(r"^[-*]\s+")


def contract_section_lines(text: str, section: str) -> list[str]:
    """Non-empty lines under `## <section>`, with one leading bullet marker removed.

    Done gates that require a declaration to be quoted in the handoff share this
    (breaking changes and removed tests). The remainder is kept verbatim so a
    contract can quote a checker line exactly.
    """
    body = sections(text).get(section.strip().lower(), "")
    lines = []
    for raw in body.splitlines():
        line = _SECTION_BULLET.sub("", raw.strip(), count=1).strip()
        if line:
            lines.append(line)
    return lines


def removal_has_reason(line: str) -> bool:
    """A `## Removed tests` line is `<count or name>: <reason>`, both sides set."""
    subject, sep, reason = line.partition(":")
    return bool(sep) and bool(subject.strip()) and bool(reason.strip())


def removal_covers(line: str) -> int:
    """How many removed tests one declaration line accounts for.

    A bare integer is that many. Any other subject is one name, or several
    names separated by commas.
    """
    subject = line.split(":", 1)[0].strip()
    if subject.isdigit():
        return int(subject)
    return len([name for name in subject.split(",") if name.strip()])


def handoff_omits(handoff: str, lines: list[str]) -> list[str]:
    """Declarations that do not appear as their own token in the handoff.

    A longer path must not satisfy a shorter one: ``removed POST /items`` is
    not listed by ``removed POST /items/{id}``. A bullet line or a sentence
    that contains the exact declaration still counts.
    """
    missing = []
    for line in lines:
        if re.search(rf"(?m)(?<!\S){re.escape(line)}(?!\S)", handoff) is None:
            missing.append(line)
    return missing


INTENT_ITEM_RE = re.compile(r"^-\s+(A\d+)\s+\[([^\]]+)\]\s+(.+)$")


def parse_intent_items(text: str) -> list[dict]:
    """`- A1 [unit] text` or `- A2 [tx, risk:transactions] text`, under `## Acceptance`."""
    items = []
    for line in sections(text).get("acceptance", "").splitlines():
        m = INTENT_ITEM_RE.match(line.strip())
        if not m:
            continue
        tags = [t.strip().lower() for t in m.group(2).split(",")]
        method = tags[0]
        if method.split(":")[0] not in METHODS:
            raise Fail(f"{m.group(1)}: unknown proof method '{method}' (use one of {sorted(METHODS)})")
        areas = []
        for tag in tags[1:]:
            if tag == "risk":
                raise Fail(f"{m.group(1)}: bare 'risk' is not a tag; write risk:<area> "
                           f"({', '.join(RISK_AREAS)})")
            if not tag.startswith("risk:"):
                continue
            area = tag.split(":", 1)[1].strip()
            if area not in RISK_AREAS:
                raise Fail(f"{m.group(1)}: unknown risk area '{area}' "
                           f"(write risk:<area>, one of {', '.join(RISK_AREAS)})")
            if area not in areas:
                areas.append(area)
        items.append({"id": m.group(1), "method": method, "risk": bool(areas),
                      "areas": areas, "migration": "migration" in tags[1:], "text": m.group(3)})
    if not items:
        raise Fail("intent.md has no acceptance items in `- A1 [method] text` form")
    return items


def parse_intent(path: Path) -> list[dict]:
    if not path.exists():
        raise Usage(f"missing {path}: write the acceptance items there first (see references/run-files.md)")
    return parse_intent_items(path.read_text())


def listed_areas(text: str) -> tuple[list[str] | None, list[str]]:
    """The `Risk areas:` names, or None when the line is absent, plus line problems."""
    matches = RISK_AREA_LINE.findall(text)
    if not matches:
        return None, ["intent.md has no `Risk areas:` line"]
    problems = []
    if len(matches) > 1:
        problems.append("intent.md has more than one `Risk areas:` line")
    names = [part.strip().lower() for part in matches[0].split(",") if part.strip()]
    if not names:
        problems.append("`Risk areas:` names nothing")
        return [], problems
    for name in names:
        if name not in RISK_AREAS and name != "none":
            problems.append(f"unknown risk area '{name}' (use {', '.join(RISK_AREAS)}, or none)")
    if "none" in names and names != ["none"]:
        problems.append("`Risk areas: none` cannot be combined with other areas")
    return names, problems


def _areas_usable(areas: list[str] | None, problems: list[str]) -> bool:
    if not areas:
        return False
    bad = ("unknown risk area", "cannot be combined", "names nothing", "more than one")
    return not any(any(token in problem for token in bad) for problem in problems)


def tagged_by_area(items: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for it in items:
        for area in it.get("areas", []):
            grouped.setdefault(area, []).append(it)
    return grouped


def tag_alignment_problems(areas: list[str], items: list[dict]) -> list[str]:
    grouped = tagged_by_area(items)
    if areas == ["none"]:
        return [f"`Risk areas: none` but {it['id']} is tagged risk:{area}"
                for area, group in grouped.items() for it in group]
    problems = []
    declared = [area for area in areas if area in RISK_AREAS]
    for area in declared:
        if area not in grouped:
            problems.append(f"{area}: no item tagged risk:{area}")
    declared_set = set(declared)
    for area, group in grouped.items():
        if area not in declared_set:
            ids = ", ".join(it["id"] for it in group)
            problems.append(f"{ids} tagged risk:{area}, which is not declared")
    return problems


def count_problem(where: str, n: int) -> str:
    noun = "item" if n == 1 else "items"
    return f"{where} has {n} acceptance {noun}; a run carries 2-6"


def count_problems(r: Run, n: int) -> list[str]:
    problems = []
    if not 2 <= n <= 6:
        problems.append(count_problem("intent.md", n))
    c = r.contract()
    if c is not None:
        cn = len(c["acceptance"])
        if not 2 <= cn <= 6:
            problems.append(count_problem("contract", cn))
    return problems


def intent_problems(r: Run) -> list[str]:
    path = r.dir / "intent.md"
    if not path.exists():
        return [f"missing {path}: write the acceptance items there first (see references/run-files.md)"]
    text = path.read_text()
    areas, problems = listed_areas(text)
    try:
        items = parse_intent_items(text)
    except (Fail, Usage) as e:
        return problems + [str(e)]
    problems += count_problems(r, len(items))
    if _areas_usable(areas, problems):
        problems += tag_alignment_problems(areas, items)
    return problems


def cmd_intent(a) -> int:
    r = Run(a.key).require()
    problems = diagnosis.build_problems(sys.modules[__name__], r) + intent_problems(r)
    if problems:
        print("INTENT INVALID:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    print("INTENT OK")
    return 0


def _waiver_line(line: str) -> tuple[str, str]:
    """(item id, quote) for a `## Waivers` line. Quote is empty when the words are missing."""
    head = re.match(r"^(A\d+)\b", line)
    if not head:
        return "", ""
    quote = re.search(r'"([^"]+)"', line)
    words = quote.group(1).strip() if quote else ""
    return head.group(1), words


def contract_waivers(text: str) -> dict[str, str]:
    """Item id → owner's quoted words, from `## Waivers`.

    The line starts with the item id. A quote may name another id without
    waiving that other item.
    """
    found = {}
    for line in contract_section_lines(text, "waivers"):
        item, words = _waiver_line(line)
        if item and words:
            found[item] = words
    return found


def unquoted_waiver_ids(text: str) -> set[str]:
    """Waiver lines that name an item but do not quote the owner's words."""
    return {item for line in contract_section_lines(text, "waivers")
            for item, words in [_waiver_line(line)] if item and not words}


def _outside_quotes(line: str) -> str:
    return re.sub(r'"[^"]*"', "", line)


def line_says_pass(line: str) -> bool:
    """`PASS` as a status word. The same word inside a quoted waiver does not count."""
    return re.search(r"\bPASS\b", _outside_quotes(line)) is not None


def run_waivers(r: Run) -> dict[str, str]:
    c = r.contract()
    return contract_waivers(c["text"]) if c else {}


def proof_is_waived(it: dict, proof: dict | None, waivers: dict[str, str]) -> bool:
    return bool(it.get("risk") and proof and proof.get("result") == "not-verified" and waivers.get(it["id"]))


def waived_ids(r: Run) -> set[str]:
    items = parse_intent(r.dir / "intent.md")
    waivers = run_waivers(r)
    latest, _ = proofs_on_build(r)
    return {it["id"] for it in items if proof_is_waived(it, latest.get(it["id"]), waivers)}


def area_covered(it: dict, proof: dict | None, area: str, waived: bool) -> bool:
    method = it["method"].split(":")[0]
    if method == "static" or (area == "transactions" and method != "tx"):
        return False
    if not proof:
        return False
    if proof["result"] == "pass":
        return True
    return proof["result"] == "not-verified" and waived


def coverage_problems(areas: list[str], items: list[dict], latest: dict, waivers: dict[str, str]) -> list[str]:
    if areas == ["none"]:
        return []
    grouped = tagged_by_area(items)
    problems = []
    for area in [a for a in areas if a in RISK_AREAS]:
        group = grouped.get(area) or []
        if not group:
            continue
        if any(area_covered(it, latest.get(it["id"]), area,
                            proof_is_waived(it, latest.get(it["id"]), waivers)) for it in group):
            continue
        if area == "transactions":
            detail = ", ".join(
                f"{it['id']} is {it['method'].split(':')[0]} "
                f"{(latest.get(it['id']) or {}).get('result', 'missing')}"
                for it in group)
            problems.append(f"transactions: needs a tx pass ({detail})")
        else:
            problems.append(f"{area}: needs a non-static pass on an item tagged risk:{area}")
    return problems


def declaration_problems(text: str, items: list[dict], latest: dict, waivers: dict[str, str]) -> list[str]:
    """Coverage for a present `Risk areas:` line. A missing line is `intent`'s failure, not done's."""
    areas, problems = listed_areas(text)
    if areas is None:
        return []
    if not _areas_usable(areas, problems):
        return problems
    return (tag_alignment_problems(areas, items)
            + coverage_problems(areas, items, latest, waivers))


# ---------------------------------------------------------------- commands: run lifecycle

def ensure_excludes(main: Path) -> None:
    exclude = Path(git(main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    exclude.parent.mkdir(parents=True, exist_ok=True)
    lines = exclude.read_text().splitlines() if exclude.exists() else []
    missing = [e for e in EXCLUDES if e not in lines]
    if missing:
        with exclude.open("a") as f:
            f.write("".join(f"{e}\n" for e in missing))


def find_contract(r: Run, ticket: str, hub_slug: str, explicit: str) -> str:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        if not p.exists():
            raise Usage(f"--contract {p} does not exist")
        return str(p)
    tasks = r.config["hub"].get("tasks_dir", "")
    candidates = []
    if hub_slug and tasks:
        candidates.append(Path(tasks).expanduser() / hub_slug / "tickets" / f"{ticket}.md")
    candidates.append(r.main / "tickets" / f"{ticket}.md")
    return next((str(c) for c in candidates if c.exists()), "")


HOLDER_STALE = dt.timedelta(minutes=30)
SESSION_ENVS = ("HARNESS_SESSION", "HARNESS_API_SESSION", "CLAUDE_SESSION_ID")
SHELLS = {"bash", "zsh", "sh", "dash", "ksh", "fish", "ash"}


def session_id() -> str:
    """A session id when the environment has one. The holder is still pid plus start time."""
    for name in SESSION_ENVS:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def process_started(pid: int) -> str:
    """Process start time, so a reused pid is not the same holder. Empty when the pid is gone.

    ``LC_ALL=C`` keeps the text stable across the holder's later commands.
    """
    if not pid_alive(pid):
        return ""
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    proc = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def ps_field(pid: int, field: str) -> str:
    if pid <= 0:
        return ""
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    proc = subprocess.run(["ps", "-o", f"{field}=", "-p", str(pid)], capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def is_shell(pid: int) -> bool:
    return Path(ps_field(pid, "comm")).name.lstrip("-") in SHELLS


def parent_pid(pid: int) -> int:
    text = ps_field(pid, "ppid")
    return int(text) if text.isdigit() else 0


def session_process(shell_pid: int) -> tuple[int, str]:
    """The process that outlives a one-shot shell: its parent, and not pid 1.

    A direct invoke (the parent is not a shell) is its own session. One step up is the
    session; walking further would land on a supervisor shared by every session.
    """
    started = process_started(shell_pid)
    if not is_shell(shell_pid):
        return shell_pid, started
    parent = parent_pid(shell_pid)
    if parent <= 1:
        return shell_pid, started
    parent_started = process_started(parent)
    if not parent_started:
        return shell_pid, started
    return parent, parent_started


def holder_identity() -> dict:
    shell = os.getppid()
    session_pid, session_started = session_process(shell)
    override = os.environ.get("CLAUDE_PID", "").strip()
    if override.isdigit():
        opid = int(override)
        ostarted = process_started(opid)
        if ostarted and opid > 1:
            session_pid, session_started = opid, ostarted
    return {
        "pid": str(shell), "started": process_started(shell),
        "session_pid": str(session_pid), "session_started": session_started,
        "session": session_id(),
    }


def holder_name(record: dict) -> str:
    pid = record.get("session_pid") or record.get("pid", "?")
    shell = record.get("pid", "")
    bits = [f"pid {pid}"]
    if shell and shell != str(pid):
        bits.append(f"shell {shell}")
    if record.get("session"):
        bits.append(f"session {record['session']}")
    return " ".join(bits)


def same_process(record_pid: str, record_started: str, pid: str, started: str) -> bool:
    return bool(started) and bool(record_started) and record_pid == pid and record_started == started


def same_holder(record: dict, holder: dict) -> bool:
    """The same shell, or the same session after that one-shot shell has exited."""
    if same_process(record.get("pid", ""), record.get("started", ""), holder["pid"], holder["started"]):
        return True
    return same_process(record.get("session_pid", ""), record.get("session_started", ""),
                        holder["session_pid"], holder["session_started"])


def recorded_process_reason(pid_s: str, started: str) -> str:
    if not pid_s:
        return "holder pid is gone"
    try:
        pid = int(pid_s)
    except ValueError:
        return "holder pid is not a number"
    current = process_started(pid)
    if not current:
        return "holder pid is gone"
    if current != started:
        return "holder start time does not match"
    return ""


def holder_stale_reason(record: dict) -> str:
    """Empty when a recorded process is still that process and the heartbeat is under 30 minutes old."""
    shell_reason = recorded_process_reason(record.get("pid", ""), record.get("started", ""))
    session_pid = record.get("session_pid", "")
    if session_pid:
        session_reason = recorded_process_reason(session_pid, record.get("session_started", ""))
        if shell_reason and session_reason:
            return session_reason
    elif shell_reason:
        return shell_reason
    try:
        when = dt.datetime.fromisoformat(record.get("heartbeat", ""))
    except ValueError:
        return "holder heartbeat is unreadable"
    current = dt.datetime.now().astimezone()
    if when.tzinfo is None:
        when = when.replace(tzinfo=current.tzinfo)
    if current - when > HOLDER_STALE:
        return "heartbeat older than 30 minutes"
    return ""


def holder_text(holder: dict) -> str:
    lines = [
        f"pid: {holder['pid']}", f"started: {holder['started']}",
        f"session_pid: {holder['session_pid']}", f"session_started: {holder['session_started']}",
        f"heartbeat: {now()}",
    ]
    if holder.get("session"):
        lines.append(f"session: {holder['session']}")
    return "".join(f"{line}\n" for line in lines)


def write_holder_fd(lock, holder: dict) -> None:
    lock.seek(0)
    lock.write(holder_text(holder))
    lock.truncate()
    lock.flush()


def acquire_run_lock(r: Run):
    """Exclusive flock for this init only. The file's contents are the holder, and they outlive the flock."""
    path = r.dir / ".lock"
    path.touch(exist_ok=True)
    lock = path.open("r+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise Fail(f"another `init {r.key}` is running right now: one live run per ticket")
    return lock


def settle_holder(r: Run, lock, take_over: bool) -> None:
    """On resume: refuse a live holder, journal a handover or a stale replacement, then record us."""
    lock.seek(0)
    record = parse_flat(lock.read())
    holder = holder_identity()
    if not record.get("pid"):
        write_holder_fd(lock, holder)
        return
    reason = holder_stale_reason(record)
    ours = same_holder(record, holder)
    if not reason and not ours and not take_over:
        raise Fail(
            f"{r.key} is held by {holder_name(record)}; heartbeat {record.get('heartbeat', '')}. "
            f"Take over with `harness init {r.key} --take-over`"
        )
    if not ours or reason:
        if not reason:
            r.journal("decided", f"holder {holder_name(record)} handed to {holder_name(holder)} (--take-over)")
        else:
            r.journal("decided",
                      f"stale holder {holder_name(record)} replaced by {holder_name(holder)} ({reason})")
    write_holder_fd(lock, holder)


def touch_holder(key: str) -> bool:
    """Refresh the heartbeat when this command's shell or session is the recorded holder."""
    try:
        r = Run(key)
    except Usage:
        return False
    path = r.dir / ".lock"
    if not r.exists() or not path.exists():
        return False
    holder = holder_identity()
    try:
        lock = path.open("r+")
    except OSError:
        return False
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        lock.seek(0)
        record = parse_flat(lock.read())
        if not same_holder(record, holder):
            return False
        write_holder_fd(lock, holder)
        return True
    finally:
        lock.close()


def heartbeat_interval() -> float:
    raw = os.environ.get("HARNESS_HEARTBEAT_SECONDS", "").strip()
    if not raw:
        return 60.0
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 60.0


def start_heartbeat(key: str) -> None:
    """Keep the stamp fresh for the life of this process. A long check must not look abandoned."""
    interval = heartbeat_interval()
    if interval <= 0:
        return

    def beat() -> None:
        while True:
            time.sleep(interval)
            try:
                touch_holder(key)
            except Exception:
                return

    threading.Thread(target=beat, name="harness-heartbeat", daemon=True).start()


def prepare_worktree(main: Path, cfg: dict, root: Path, log: Path) -> list[str]:
    """Copy listed untracked files (secrets included, never printed) and run the setup command."""
    notes = []
    for rel in cfg["worktree"].get("copy", []):
        src, dst = main / rel, root / rel
        if not src.exists():
            notes.append(f"WARN copy: {rel} is missing in the main checkout")
        elif not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            notes.append(f"COPIED {rel}")
        elif hashlib.sha256(src.read_bytes()).digest() != hashlib.sha256(dst.read_bytes()).digest():
            notes.append(f"WARN drift: {rel} differs between main and the worktree (left as is)")
    setup = (cfg["commands"].get("setup") or "").strip()
    if setup:
        res = run_command(setup, root, log)
        notes.append(f"{'SETUP ok' if res['exit'] == 0 else 'WARN setup failed → tail -50 ' + str(log)}")
    return notes


@contextlib.contextmanager
def worktree_at(r: Run, ref: str, label: str, notes: list | None = None):
    """A prepared, throwaway, detached worktree of `ref` (sha, tag or branch).

    Lives at `.worktrees/_<label>-<key>` and is removed on the way out, however
    the block ends. A leftover from a killed run is removed first. Preparing is
    best effort: a failed setup shows in `logs/setup-<label>.log`, and in `notes` when given.
    """
    root = r.main / ".worktrees" / f"_{label}-{r.key}"
    if root.exists():
        git(r.main, "worktree", "remove", "--force", str(root))
    try:
        git(r.main, "worktree", "add", "--quiet", "--detach", str(root), ref)
        prepared = prepare_worktree(r.main, r.config, root, r.dir / "logs" / f"setup-{label}.log")
        if notes is not None:
            notes.extend(prepared)
        yield root
    finally:
        git(r.main, "worktree", "remove", "--force", str(root), check=False)
        git(r.main, "worktree", "prune", check=False)


def cmd_init(a) -> int:
    if a.adhoc:
        if not SLUG_RE.match(a.adhoc):
            raise Usage("--adhoc needs a kebab-case slug of at most 4 words")
        key = f"adhoc-{a.adhoc}"
    elif a.ticket and TICKET_RE.match(a.ticket):
        key = a.ticket.upper()
    else:
        raise Usage("give a ticket id like ABC-123, or --adhoc <slug>. Never invent a ticket id.")
    if a.no_reality_check and a.unattended:
        raise Usage("--no-reality-check is the owner's override; an unattended run cannot skip the repo reality check")
    if a.take_over and a.unattended:
        raise Usage("--take-over needs the owner; an unattended run cannot take a live holder")
    if a.investigate and a.unattended:
        raise Usage("--investigate waits on the owner at the diagnosis gate; it cannot run --unattended")
    if a.investigate and a.contract:
        raise Usage("--investigate takes no --contract: the Diagnosis writes the run's contract")
    r = Run(key)
    if a.release_branch is not None:
        if not a.investigate and not diagnosis.investigates(r.state()):
            raise Usage("--release-branch names where a Hotfix lands: it belongs to an --investigate run")
        hotfix.check_name(sys.modules[__name__], r, a.release_branch)
    if a.deployed and not a.investigate and not diagnosis.investigates(r.state()):
        raise Usage("--deployed names the broken release: it belongs to an --investigate run")
    ensure_excludes(r.main)
    cfg = r.config["repo"]

    r.dir.mkdir(parents=True, exist_ok=True)
    lock = acquire_run_lock(r)  # held until this process exits; the file keeps the holder after that

    if r.exists():
        s = r.state()
        if a.investigate and not diagnosis.investigates(s):
            raise Usage(f"{key} is already an ordinary build run; --investigate only starts a new run")
        if a.unattended and diagnosis.investigates(s):
            raise Usage(f"{key} is an investigate run; it cannot run --unattended")
        settle_holder(r, lock, bool(a.take_over))
        if a.deployed:
            diagnosis.set_deployed(sys.modules[__name__], r, a.deployed)
        blocked = ""
        if a.release_branch:
            blocked = hotfix.set_release_branch(sys.modules[__name__], r, a.release_branch)
        s = r.state()
        print(f"RESUME {key} status={s.get('status')} lane={s.get('lane') or '-'}")
        if diagnosis.investigates(s):
            print(f"KIND=investigate gate={s.get('gate') or 'open'}")
        print(f"ROOT={s.get('worktree')}\nRUN={r.dir}")
        if blocked:
            print(f"BLOCKED by {blocked}")
        return 0

    hub_slug = a.hub or ""
    if hub_slug and not r.config["hub"].get("tasks_dir"):
        raise Usage("--hub given but [hub] tasks_dir is empty in .harness/config.toml")
    contract = "" if a.investigate else find_contract(r, key, hub_slug, a.contract or "")
    if not contract and not a.adhoc and not a.investigate:
        raise Usage(f"no contract for {key}: pass --contract <file>, put it at tickets/{key}.md, "
                    f"or write one with `autopilot ticket {key} --contract <file>`")

    base, remote = cfg["base"], cfg["remote"]
    branch = cfg["branch_prefix"] + key.lower()
    root = r.main / ".worktrees" / key
    contract_text = Path(contract).read_text() if contract else ""
    if contract and not a.no_reality_check:
        early = reality.reality_problems(contract_text, files=False)
        if early:
            raise Fail("; ".join(early))
    has_remote = run(["git", "-C", str(r.main), "remote", "get-url", remote]).returncode == 0
    if has_remote:
        git(r.main, "fetch", "--quiet", remote, base)
        start = f"{remote}/{base}"
    else:
        start = base
    if contract and not a.no_reality_check:
        problems = reality.reality_problems(contract_text, r.main, ref=start)
        if problems:
            raise Fail("; ".join(problems))
    base_sha = git(r.main, "rev-parse", start)
    deployed_sha, no_deployed, deployed_name = (
        diagnosis.deployed_ref(sys.modules[__name__], r, a.deployed or "") if a.investigate else ("", "", ""))
    r.dir.mkdir(parents=True, exist_ok=True)
    for sub in ("verify", "reports", "logs", *(["evidence"] if a.investigate else [])):
        (r.dir / sub).mkdir(exist_ok=True)
    if not root.exists():
        git(r.main, "worktree", "add", "--quiet", "-b", branch, str(root), start)
        for line in prepare_worktree(r.main, r.config, root, r.dir / "logs" / "setup.log"):
            print(line)
    inputs = r.dir / "inputs.md"
    if not inputs.exists():
        inputs.write_text(f"# {key} inputs (verbatim, append-only)\n\n")
    if contract and a.contract:
        # The source is often a scratch path. The run keeps its own copy, and state names that copy.
        dest = (r.dir / "contract.md").resolve()
        src = Path(contract).resolve()
        if src != dest:
            shutil.copyfile(src, dest)
        contract = str(dest)
    investigation = {}
    if a.investigate:
        investigation = {"kind": diagnosis.KIND, "lane": "full", "lane_reason": "investigate run",
                         "deployed_sha": deployed_sha, "deployed_ref": deployed_name,
                         "release_branch": a.release_branch or "",
                         "no_reality_check": str(bool(a.no_reality_check)).lower()}
    write_flat(r.state_path, {
        "ticket": key, "status": "intake", "lane": "", "lane_reason": "",
        "contract": contract, "hub_slug": hub_slug, "unattended": str(bool(a.unattended)).lower(),
        "branch": branch, "worktree": str(root), "base": base, "base_sha": base_sha,
        "waiting": "", "waiting_reason": "", "waiting_since": "", "pr": "",
        "harness_version": harness_version(), "started": now(), "delivered": "",
        **investigation,
    })
    snapshot_main(r)
    r.journal("started", f"worktree {root} on {branch} from {start}@{base_sha[:10]}")
    if a.no_reality_check:
        r.journal("decided", "repo reality check skipped (--no-reality-check)")
    write_holder_fd(lock, holder_identity())
    todo = ("(investigate: write diagnosis.md and contract.md in RUN)" if a.investigate
            else "(adhoc: write intent.md from inputs.md)")
    print(f"NEW {key}\nROOT={root}\nRUN={r.dir}\nCONTRACT={contract or todo}")
    if a.investigate:
        print(f"DEPLOYED={deployed_sha or f'unknown ({no_deployed})'}")
    notes_fn = getattr(adapter(r), "init_notes", None)
    for line in notes_fn(r, sys.modules[__name__]) if notes_fn else []:
        print(line)
    return 0


def watcher_state(s: dict) -> dict:
    """The stable shape watchers (Autopilot, Tower) read. They never parse state.yaml themselves."""
    # An owner fix reopens a closed run: its Verdict is not shown again until `done` closes it.
    closed = s.get("closed_verdict") and s.get("status") in ("delivered", "cleaned")
    ended = {"verdict": s["closed_verdict"]} if closed else {}
    return {
        **ended,
        "status": s.get("status", ""),
        "waiting": s.get("waiting", ""),
        "waiting_reason": s.get("waiting_reason", ""),
        "pr": s.get("pr", ""),
        "done": s.get("status") in ("delivered", "cleaned", "stopped"),
    }


def cmd_state(a) -> int:
    r = Run(a.key).require()
    if a.set:
        pairs = {}
        for kv in a.set:
            if "=" not in kv:
                raise Usage(f"expected KEY=VALUE, got {kv}")
            k, v = kv.split("=", 1)
            pairs[k] = v
        r.set(**pairs)
    s = r.state()
    if a.json:
        print(json.dumps(watcher_state(s), sort_keys=True))
    elif a.get:
        print(s.get(a.get, ""))
    elif not a.set:
        print("".join(f"{k}: {v}\n" for k, v in s.items()), end="")
    return 0


def cmd_note(a) -> int:
    r = Run(a.key).require()
    r.journal(a.kind, " ".join(a.text))
    print(f"NOTED {a.kind}")
    return 0


def cmd_wait(a) -> int:
    r = Run(a.key).require()
    if a.who == "clear":
        r.set(waiting="", waiting_reason="", waiting_since="", waiting_cap="")
        r.journal("resumed", "waiting cleared")
        print(f"RESUMED {a.key}")
        return 0
    if not a.reason:
        raise Usage("a waiting state needs a reason")
    r.set(waiting=a.who, waiting_reason=a.reason, waiting_since=now(), waiting_cap="")
    r.journal("blocked", f"waiting on {a.who}: {a.reason}")
    print(f"WAITING-{a.who.upper()} {a.key} {a.reason}")
    return 3


def cmd_lane(a) -> int:
    r = Run(a.key).require()
    touches = a.touches if isinstance(a.touches, list) else [a.touches] if a.touches else []
    categories = [part.strip() for item in touches for part in item.split(",") if part.strip()]
    if categories or not a.escalate:  # an escalation that names nothing keeps the earlier declaration
        r.set(lane_touches=",".join(categories))
    if a.escalate:
        r.set(lane="full", lane_reason=f"escalated: {a.escalate}")
        r.journal("decided", f"lane full (escalated: {a.escalate})")
        print(f"LANE full · escalated: {a.escalate}")
        return 0
    if diagnosis.investigates(r.state()):
        r.set(lane="full", lane_reason="investigate run")
        r.journal("decided", "lane full (investigate run)")
        print("LANE full · investigate run")
        return 0
    full_if = set(r.config["lane"]["full_if"])
    reasons = [f"touches {t}" for t in categories if t in full_if]
    c = r.contract()
    text = (c["goal"] + "\n" + "\n".join(c["acceptance"])).lower() if c else ""
    if not c:
        intent = r.dir / "intent.md"
        text = intent.read_text().lower() if intent.exists() else ""
    for word, cat in CONSEQUENCE_WORDS.items():
        if cat in full_if and re.search(rf"\b{re.escape(word)}", text):
            reasons.append(f"mentions '{word}' ({cat})")
    if a.modules > 1:
        reasons.append(f"{a.modules} modules")
    if a.open_questions > 0:
        reasons.append(f"{a.open_questions} open question(s)")
    if c:
        if c["open"].strip().lower().rstrip(".") not in ("", "none"):
            reasons.append("contract ## Open is not 'none'")
        sentences = len([s for s in re.split(r"(?<=[.!?])\s+", c["goal"].strip()) if s])
        if sentences > 3:
            reasons.append(f"goal is {sentences} sentences")
    lane = "full" if reasons else "quick"
    reason = "; ".join(dict.fromkeys(reasons)) or "one module, short goal, no consequence category"
    r.set(lane=lane, lane_reason=reason)
    r.journal("decided", f"lane {lane} ({reason})")
    print(f"LANE {lane} · {reason}")
    return 0


# ---------------------------------------------------------------- clarify

def clarify_path(r: Run) -> Path:
    s, tasks = r.state(), r.config["hub"].get("tasks_dir", "")
    if s.get("hub_slug") and tasks:
        return Path(tasks).expanduser() / s["hub_slug"] / "clarify" / f"{r.key}.md"
    return r.dir / "clarify.md"


def parse_clarify(path: Path) -> list[dict]:
    if not path.exists():
        return []
    blocks = []
    for chunk in re.split(r"(?m)^## (Q\d+)\s*$", path.read_text())[1:]:
        if re.match(r"^Q\d+$", chunk):
            blocks.append({"id": chunk})
        else:
            for line in chunk.splitlines():
                m = re.match(r"^(\w+):\s*(.*)$", line)
                if m and m.group(1) not in blocks[-1]:
                    blocks[-1][m.group(1)] = m.group(2).strip()
    return blocks


def set_clarify_block(path: Path, qid: str, fields: dict) -> None:
    """Replace named fields inside one `## Qn` block. A missing field is appended."""
    text = path.read_text()
    m = re.search(rf"(?ms)^## {re.escape(qid)}\s*$(.*?)(?=^## Q\d+\s*$|\Z)", text)
    if not m:
        raise Fail(f"no {qid} in {path}")
    block = m.group(1)
    for key, value in fields.items():
        line = f"{key}: {value}"
        if re.search(rf"(?m)^{key}:", block):
            block = re.sub(rf"(?m)^{key}:.*$", lambda _, line=line: line, block, count=1)
        else:
            block = block.rstrip("\n") + f"\n{line}\n"
    path.write_text(text[:m.start(1)] + block + text[m.end(1):])


def answer_clarify(r: Run, path: Path, qs: list[dict], a) -> int:
    """Record one answer. A second answer needs --replace, and the journal keeps the old text."""
    qid = (a.qid or "").strip()
    if re.fullmatch(r"(?i)q\d+", qid):
        qid = qid.upper()
    text = (a.text or "").strip()
    who = (a.by or "").strip()
    if not (qid and text and who and a.source):
        raise Usage('clarify answer needs <Qn> "<text>" --by <who> --source session|linear|telegram')
    if any(c in text + who for c in "\n\r"):
        raise Usage("the answer and --by are one line; join line breaks with spaces")
    found = next((q for q in qs if q["id"] == qid), None)
    if found is None:
        raise Fail(f"no {qid} in {path}")
    old = found.get("answer") or ""
    if found.get("status") == "ANSWERED" and not a.replace:
        raise Fail(f"{qid} already has an answer; pass --replace to change it")
    set_clarify_block(path, qid, {
        "status": "ANSWERED",
        "answer": text,
        "source": a.source,
        "answered": now(),
        "answered_by": who,
    })
    if found.get("status") == "ANSWERED":
        r.journal("decided", f"{qid} replaced by {who} ({a.source}): {text} (was: {old})")
    else:
        r.journal("decided", f"{qid} answered by {who} ({a.source}): {text}")
    still_blocking = [
        q for q in parse_clarify(path)
        if q.get("blocking") == "true" and q.get("status") != "ANSWERED"
    ]
    if r.state().get("waiting") == "clarify":
        if not still_blocking:
            r.set(waiting="", waiting_reason="", waiting_since="")
        else:
            named = r.state().get("waiting_reason", "").split(" ", 1)[0]
            if named not in {q["id"] for q in still_blocking}:
                r.set(waiting_reason=f"{still_blocking[0]['id']} {path}")
    print(f"ANSWERED {qid}")
    return 0


def add_question(r: Run, context: str, options: str, blocking: bool, assumed: str = "", stage: str = "work") -> str:
    """Append one `## Qn` block to the run's clarify file and return its id."""
    path = clarify_path(r)
    qid = f"Q{len(parse_clarify(path)) + 1}"
    block = (f"\n## {qid}\nstatus: OPEN\nblocking: {str(blocking).lower()}\n"
             f"asked: {now()} ({stage})\ncontext: {context}\noptions: {options}\n"
             f"assumed: {assumed}\nanswer:\nsource:\nanswered:\nanswered_by:\ncause:\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(block)
    r.journal("blocked" if blocking else "decided",
              f"{qid} {'blocking' if blocking else 'assumed: ' + assumed} → {path}")
    return qid


def cmd_clarify(a) -> int:
    r = Run(a.key).require()
    path = clarify_path(r)
    qs = parse_clarify(path)
    if a.action == "answer":
        return answer_clarify(r, path, qs, a)
    if a.action == "ask":
        if not (a.context and a.options):
            raise Usage("clarify ask needs --context and --options")
        if not a.blocking and not a.assumed:
            raise Usage("a non-blocking question needs --assumed (what the run does meanwhile)")
        qid = add_question(r, a.context, a.options, a.blocking, a.assumed or "", a.stage)
        if a.blocking and r.state().get("unattended") == "true":
            r.set(waiting="clarify", waiting_reason=f"{qid} {path}", waiting_since=now())
            print(f"WAITING-HUB {r.key} {qid} {path}")
            return 3
        print(f"ASKED {qid} {path}")
        return 0
    # status
    open_blocking = [q for q in qs if q.get("blocking") == "true" and q.get("status") != "ANSWERED"]
    for q in qs:
        print(f"{q['id']} {q.get('status', '?')} blocking={q.get('blocking')} answer={q.get('answer') or '-'}")
    if open_blocking:
        print(f"BLOCKED by {', '.join(q['id'] for q in open_blocking)} ({path})")
        return 3
    print(f"CLEAR {len(qs)} question(s)")
    return 0


# ---------------------------------------------------------------- tripwire

def main_dirt(r: Run) -> list[str]:
    return sorted(l for l in git(r.main, "status", "--porcelain").splitlines() if l.strip())


def snapshot_main(r: Run) -> None:
    (r.dir / "tripwire.txt").write_text("\n".join(main_dirt(r)) + "\n")


def tripwire_new(r: Run) -> list[str]:
    snap = r.dir / "tripwire.txt"
    before = set(snap.read_text().splitlines()) if snap.exists() else set()
    return [l for l in main_dirt(r) if l not in before]


def cmd_tripwire(a) -> int:
    r = Run(a.key).require()
    if a.action == "snapshot":
        snapshot_main(r)
        print("SNAPSHOT main tree")
        return 0
    new = tripwire_new(r)
    if new:
        print("TRIPPED: new changes in the MAIN checkout (an edit missed the worktree):")
        print("\n".join(f"  {l}" for l in new))
        return 1
    print("CLEAN main tree")
    return 0


# ---------------------------------------------------------------- checks (adapter commands)

def adapter(r: Run):
    name = r.config["adapter"].get("name", "generic")
    try:
        return importlib.import_module(f"adapters.{name}")
    except ModuleNotFoundError:
        return importlib.import_module("adapters.generic")


def expand(cmd: str, r: Run) -> str:
    """Fill run placeholders: {root}, {sim}, {mock_port}, {port}/{inspector} (API ledger)."""
    s = r.state()
    for key, field, how in (("{sim}", "sim_udid", "harness.py ios sim <T> claim"),
                            ("{mock_port}", "mock_port", "harness.py ios mock <T> start <scenario>"),
                            ("{port}", "api_port", "harness.py api server <T> start"),
                            ("{inspector}", "api_inspector", "harness.py api server <T> start")):
        if key in cmd:
            if not s.get(field):
                raise Usage(f"{key} needs a value first: run `{how}`")
            cmd = cmd.replace(key, s[field])
    return cmd.replace("{root}", shlex.quote(s.get("worktree", "")))


def adapter_redact(ad, r):
    """Optional adapter.redact(text, r) → scrubbed text for durable verify artifacts."""
    fn = getattr(ad, "redact", None)
    if not callable(fn):
        return None
    return lambda text: fn(text, r)


def run_command(cmd: str, cwd: Path, log: Path, regex: str = "", count_tests=None, redact=None) -> dict:
    """Run one shell command; a test command whose regex counts 0 tests is a failure.

    When `redact` is set (API adapter), scrub auth in the log file only. `res["cmd"]`
    stays the real command so `--baseline` can re-run it; callers scrub cmd when
    writing durable JSON artifacts.
    """
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    p = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, env=env)
    out = p.stdout + p.stderr
    log.write_text(redact(out) if redact else out)
    res = {"cmd": cmd, "exit": p.returncode, "raw_exit": p.returncode, "log": str(log)}
    if regex and count_tests:
        res["tests_ran"] = count_tests(regex, out)
        if res["tests_ran"] == 0:
            res["exit"] = res["exit"] or 1
            res["why"] = "0 tests ran"
    return res


def scrub_result_cmd(res: dict, scrub) -> dict:
    """Copy of a run_command result with cmd scrubbed for verify JSON (not for re-exec)."""
    if not scrub:
        return res
    return {**res, "cmd": scrub(res["cmd"])}


# Third failure in a row stops. LINT has no cap. ENV_FLAKY's free retry does not count;
# once that retry is spent, ENV_FLAKY uses this same cap. ENV_BLOCKED and UNVERIFIABLE never do.
FAILURE_CLASSES = (
    "BUILD_FAIL", "TEST_FAIL", "RUNTIME_BROKEN", "LINT",
    "ENV_FLAKY", "ENV_BLOCKED", "UNVERIFIABLE",
)
RETRY_CAP = {"BUILD_FAIL": 2, "TEST_FAIL": 2, "RUNTIME_BROKEN": 2, "ENV_FLAKY": 2}
CHECK_STEP = {"typecheck": "build", "lint": "lint", "test": "test"}
STEP_CLASS = {"build": "BUILD_FAIL", "lint": "LINT", "test": "TEST_FAIL", "server": "RUNTIME_BROKEN"}
METHOD_STEP = {"unit": "test", "e2e": "test", "api": "server"}


def failure_signature(text: str, root: Path) -> str:
    """Normalized failing lines, so the same failure on base and branch compares equal."""
    text = text.replace(str(root), "ROOT")
    lines = [l for l in text.splitlines() if re.search(r"(?i)\b(fail|failed|error|assert)", l)]
    lines = lines or text.splitlines()[-30:]
    norm = sorted({re.sub(r"\b[0-9a-f]{7,40}\b|\d+(\.\d+)?\s*m?s\b|\d+", "#", l).strip() for l in lines})
    return hashlib.sha256("\n".join(norm).encode()).hexdigest()[:16]


def failure_evidence(output: str, why: str = "") -> str:
    """Last evidence line of a failed command, skipping a `failure-class:` directive."""
    lines = []
    for raw in (output or "").splitlines():
        line = re.sub(r"\s+", " ", raw.strip())
        if not line or line.lower().startswith("failure-class:"):
            continue
        lines.append(line)
    if not lines:
        return (why or "no output")[:240]
    return lines[-1][:240]


def classify_failure(ad, step: str, output: str, r: Run) -> str:
    """Step default, refined by an optional adapter `failure_class(step, output, run)` hook."""
    fn = getattr(ad, "failure_class", None)
    if callable(fn):
        try:
            got = fn(step, output, r)
        except Exception as e:
            print(f"WARN failure_class hook failed: {e}")
            got = None
        if isinstance(got, str) and got in FAILURE_CLASSES:
            return got
    return STEP_CLASS[step]


def _failure_count(state: dict, klass: str) -> int:
    raw = state.get(f"fail_{klass}", "")
    return int(raw) if raw.isdigit() else 0


def apply_failure(r: Run, klass: str, step: str, evidence: str, blocked_name: str = "") -> tuple[int, str]:
    """Record one failure. Returns `(count, kind)` with kind free, blocked, unverifiable, capped, or record.

    ENV_FLAKY: the first failure and its one retry leave the count unchanged. Later failures
    count, and the third counted one stops. The free retry is per step. A pass resets the
    count and that step's free retry.
    """
    state = r.state()
    key = f"fail_{klass}"
    current = _failure_count(state, klass)
    updates: dict = {f"fail_step_{step}": klass}
    if klass == "ENV_BLOCKED":
        updates[key] = current + 1
        if blocked_name:
            updates[f"blocked_{blocked_name}"] = evidence
        r.set(**updates)
        r.journal("blocked", f"ENV_BLOCKED {blocked_name or step}: {evidence}")
        return current + 1, "blocked"
    if klass == "UNVERIFIABLE":
        updates[key] = current + 1
        r.set(**updates)
        r.journal("failed", f"UNVERIFIABLE {step}: {evidence}")
        return current + 1, "unverifiable"
    free_key = f"fail_free_{step}"
    if klass == "ENV_FLAKY" and state.get(free_key, "") != "used":
        phase = state.get(free_key, "")
        updates[key] = current
        updates[free_key] = "used" if phase == "pending" else "pending"
        r.set(**updates)
        r.journal("failed", f"ENV_FLAKY {step}: {evidence} (does not count)")
        return current, "free"
    count = current + 1
    updates[key] = count
    r.set(**updates)
    r.journal("failed", f"{klass} {step}: {evidence}")
    cap = RETRY_CAP.get(klass)
    if cap is not None and count > cap:
        return count, "capped"
    return count, "record"


def reset_failure(r: Run, step: str) -> None:
    """A pass resets the count of the step's class and of the class it last failed as."""
    state = r.state()
    klasses = []
    for klass in (STEP_CLASS[step], state.get(f"fail_step_{step}", "")):
        if klass and klass not in klasses and state.get(f"fail_{klass}", "").isdigit():
            klasses.append(klass)
    if not klasses:
        return
    updates: dict = {f"fail_{klass}": 0 for klass in klasses}
    if "ENV_FLAKY" in klasses:
        updates[f"fail_free_{step}"] = ""
    caps = [c for c in state.get("waiting_cap", "").split(",") if c]
    cleared = [k for k in klasses if k in caps]
    if cleared:
        left = [c for c in caps if c not in klasses]
        if left:
            updates["waiting_cap"] = ",".join(left)
        else:
            updates.update(waiting="", waiting_reason="", waiting_since="", waiting_cap="")
            r.journal("resumed", f"{step} passed; {', '.join(cleared)} count reset")
    r.set(**updates)
    if cleared:
        _drop_cap_needs(r, cleared)


def _insert_needs(text: str, entry: str, klass: str) -> str:
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r"^##\s+Needs you\s*$", line, re.I)), None)
    if start is None:
        extra = f"\n## Needs you\n{entry}\n"
        if not re.search(r"(?m)^##\s+Decided for you\s*$", text, re.I):
            extra += "\n## Decided for you\n- Stopped for a retry cap.\n"
        return text.rstrip() + "\n" + extra
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    kept = []
    for line in lines[start + 1:end]:
        stripped = line.strip()
        if stripped == NOTHING_LINE:
            continue
        if stripped.startswith("- [risk]") and f"{klass} " in stripped and "in a row" in stripped:
            continue
        kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    body = (kept + ["", entry]) if kept else [entry]
    # A replaced Needs-you section must not keep a blank that glues it to the next heading.
    merged = lines[:start + 1] + body + ([""] if end < len(lines) else []) + lines[end:]
    return "\n".join(merged).rstrip() + "\n"


def _drop_cap_needs(r: Run, klasses: list[str]) -> None:
    """Remove the cap's Needs-you lines. An empty section becomes the nothing-needs-you line."""
    path = r.dir / "handoff.md"
    if not path.exists():
        return
    text = path.read_text()
    for klass in klasses:
        text = _remove_cap_line(text, klass)
    path.write_text(text)


def _remove_cap_line(text: str, klass: str) -> str:
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r"^##\s+Needs you\s*$", line, re.I)), None)
    if start is None:
        return text
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    kept = []
    for line in lines[start + 1:end]:
        stripped = line.strip()
        if stripped.startswith("- [risk]") and f"{klass} " in stripped and "in a row" in stripped:
            continue
        if stripped:
            kept.append(line)
    body = kept if any(line.strip().startswith("-") for line in kept) else [NOTHING_LINE]
    merged = lines[:start + 1] + body + ([""] if end < len(lines) else []) + lines[end:]
    return "\n".join(merged).rstrip() + "\n"


def apply_round_cap(r: Run, reviews: list[dict], number: int) -> int:
    """Round 3 or later ended with a P1/P2 open: one Needs-you entry, then wait."""
    listed = ", ".join(
        f"{f['id']} ({f['severity']}) {f.get('file', '')}".rstrip()
        for f in review_rounds.open_blocking(reviews)) or "none"
    files = ", ".join(review_rounds.repeat_files(reviews)) or "none"
    entry = (f"- [risk] Review round {number} ended with open findings: {listed}. "
             f"Files flagged in more than one round: {files}. The run is waiting on you.")
    reason = f"Review round {number} ended with open findings: {listed}"
    r.set(waiting="owner", waiting_reason=reason, waiting_since=now(),
          review_cap_head=r.head(), review_cap_round=str(number), review_extra="")
    r.journal("blocked", f"waiting on owner: {reason}")
    path = r.dir / "handoff.md"
    if path.exists():
        text = "\n".join(
            line for line in path.read_text().splitlines()
            if not line.strip().startswith("- [risk] Review round ")) + "\n"
        path.write_text(_insert_needs(text, entry, "Review round"))
    else:
        path.write_text(
            f"# {r.key} handoff\n\n## Needs you\n{entry}\n\n"
            "## Decided for you\n"
            "- Stopped at the review round cap.\n")
    print(f"NEEDS-YOU {entry[2:]}")
    print(f"WAITING-OWNER {r.key} {reason}")
    return 3


def write_needs_you(r: Run, klass: str, count: int, evidence: str) -> None:
    """At a retry cap: waiting on the owner, and one Needs-you entry quoting the last evidence line."""
    entry = (f"- [risk] {klass} {count} in a row. Last evidence: {evidence}. "
             f"The run is waiting on you.")
    reason = f"{klass} {count} in a row. Last evidence: {evidence}"
    caps = [c for c in r.state().get("waiting_cap", "").split(",") if c]
    if klass not in caps:
        caps.append(klass)
    r.set(waiting="owner", waiting_reason=reason, waiting_since=now(), waiting_cap=",".join(caps))
    r.journal("blocked", f"waiting on owner: {reason}")
    path = r.dir / "handoff.md"
    if path.exists():
        path.write_text(_insert_needs(path.read_text(), entry, klass))
    else:
        path.write_text(
            f"# {r.key} handoff\n\n## Needs you\n{entry}\n\n"
            "## Decided for you\n"
            f"- Stopped at the {klass} retry cap.\n")
    print(f"NEEDS-YOU {entry[2:]}")
    print(f"WAITING-OWNER {r.key} {reason}")


def failure_history_problems(r: Run, text: str) -> list[str]:
    """Each recorded class must appear with its current count, including 0 after a pass."""
    missing = []
    state = r.state()
    for klass in FAILURE_CLASSES:
        raw = state.get(f"fail_{klass}", "")
        if not raw.isdigit():
            continue
        if re.search(rf"(?<![A-Za-z_]){klass} {int(raw)}(?!\d)", text) is None:
            missing.append(f"{klass} {int(raw)}")
    if not missing:
        return []
    return ["handoff must list failure history: " + ", ".join(missing)]


def observe_flaky(r: Run, ad, where: str, cmd: str, res: dict, build: str) -> None:
    """Feed one test run to the flaky record, naming tests with the adapter's `failed_tests` if it has one."""
    log = Path(res["log"])
    flaky.observe(r, where, cmd, res["exit"] == 0, log.read_text(), build, now(),
                  getattr(ad, "failed_tests", flaky.failed_tests))


def test_notes(ad, log: Path) -> list[str]:
    """Adapter hook: extra lines `checks` prints under the test result."""
    fn = getattr(ad, "test_notes", None)
    return fn(log.read_text()) if callable(fn) else []


def claimed_sim_problem(r: Run) -> str:
    """Adapter hook: the claimed simulator is not the one the pin names."""
    fn = getattr(adapter(r), "claimed_sim_problem", None)
    if not callable(fn):
        return ""
    return str(fn(r) or "")


def cmd_checks(a) -> int:
    r = Run(a.key).require()
    problem = claimed_sim_problem(r)
    if problem:
        raise Fail(problem)
    cmds, root, ad = r.config["commands"], r.root, adapter(r)
    scrub = adapter_redact(ad, r)
    results = []
    state = r.state()
    for name in ("typecheck", "lint", "test"):
        cmd = (cmds.get(name) or "").strip()
        if not cmd:
            continue
        blocked = state.get(f"blocked_{name}", "")
        if blocked:
            results.append({
                "name": name, "cmd": cmd, "exit": 1, "log": "",
                "class": "ENV_BLOCKED", "kind": "blocked", "why": blocked, "skipped": True,
            })
            continue
        files = " ".join(shlex.quote(f) for f in a.files) if a.files else ""
        cmd = cmd.replace("{files}", files)
        # A fresh Run: lint or typecheck may have rewritten files, and build_id is cached.
        build = Run(r.key).build_id() if name == "test" else ""
        res = run_command(expand(cmd, r), root, r.dir / "logs" / f"check-{name}.log",
                          cmds.get("tests_ran_regex", "") if name == "test" else "", ad.count_tests,
                          redact=scrub)
        res = {"name": name, **res}
        if name == "test":
            observe_flaky(r, ad, "checks test", scrub(cmd) if scrub else cmd, res, build)
        if res["exit"] == 0:
            reset_failure(r, CHECK_STEP[name])
        results.append(res)
    if not results:
        print("FAIL no check commands configured in .harness/config.toml [commands] (try `harness.py detect`)")
        return 1

    if a.baseline and not a.files:
        baseline_known_red(r, results)

    capped = []
    for res in results:
        if res["exit"] == 0 or res.get("skipped"):
            continue
        step = CHECK_STEP[res["name"]]
        log = Path(res["log"]) if res.get("log") else None
        output = log.read_text() if log and log.is_file() else ""
        if res.get("known_red"):
            if output:
                r.set(**{f"known_red_{res['name']}": failure_signature(output, r.root)})
            reset_failure(r, step)
            continue
        if output and r.state().get(f"known_red_{res['name']}") == failure_signature(output, r.root):
            continue
        evidence = failure_evidence(output, res.get("why", ""))
        klass = classify_failure(ad, step, output, r)
        count, kind = apply_failure(r, klass, step, evidence, res["name"])
        res["class"], res["count"], res["kind"] = klass, count, kind
        if kind == "blocked":
            res["why"] = evidence
        if kind == "capped":
            capped.append((klass, count, evidence))

    ok = all(res["exit"] == 0 or res.get("known_red") for res in results)
    for res in results:
        if res.get("kind") == "blocked" or res.get("skipped"):
            print(f"BLOCKED {res['name']}: {res.get('why', '')}")
            continue
        label = "PASS" if res["exit"] == 0 else "KNOWN-RED" if res.get("known_red") else "FAIL"
        why = f" ({res['why']})" if res.get("why") and label == "FAIL" else ""
        klass = ""
        if label == "FAIL" and res.get("class"):
            klass = f" {res['class']} {res['count']}"
            if res.get("kind") == "free":
                klass += " free"
        tail = f"  → tail -50 {res['log']}" if label == "FAIL" and res.get("log") else ""
        print(f"{label} {res['name']}{why}{klass}{tail}")
        if res["name"] == "test":
            for note in test_notes(ad, Path(res["log"])):
                print(f"  {note}")
    if not ok and not a.baseline and any(
            res["exit"] and "why" not in res and res.get("kind") not in ("blocked",) and not res.get("skipped")
            for res in results):
        print("If these failures also happen on base, re-run with --baseline to prove them known-red.")
    for klass, count, evidence in capped:
        write_needs_you(r, klass, count, evidence)
    if not a.files:
        persisted = [scrub_result_cmd(res, scrub) for res in results]
        (r.dir / "verify" / "checks.json").write_text(json.dumps(
            {"build": r.build_id(), "at": now(), "ok": ok, "results": persisted}, indent=2))
    if capped:
        return 3
    return 0 if ok else 1


def baseline_known_red(r: Run, results: list[dict]) -> None:
    """Re-run each failing command on base in a throwaway worktree. Same failure → known-red."""
    failing = [res for res in results if res["exit"] != 0 and "why" not in res]
    if not failing:
        return
    with worktree_at(r, r.state()["base_sha"], "base") as base_root:
        for res in failing:
            log = Path(res["log"]).with_name(Path(res["log"]).stem + "-base.log")
            base = run_command(res["cmd"], base_root, log)
            mine = failure_signature(Path(res["log"]).read_text(), r.root)
            theirs = failure_signature(log.read_text(), base_root)
            res["baseline"] = {"exit": base["exit"], "log": str(log), "same_signature": mine == theirs}
            res["known_red"] = base["exit"] != 0 and mine == theirs


def cmd_detect(a) -> int:
    main = main_root()
    name = a.adapter or load_config(main)["adapter"].get("name", "generic")
    try:
        ad = importlib.import_module(f"adapters.{name}")
    except ModuleNotFoundError:
        raise Usage(f"no adapter named {name}")
    found = ad.detect(main)
    print(f"# detected: stack={found.get('stack')} runner={found.get('runner') or '?'} (adapter {name})")
    print("[commands]")
    for k in ("typecheck", "lint", "test", "tests_ran_regex"):
        print(f"{k} = {json.dumps(found.get(k, ''))}")
    for probe, command in getattr(ad, "PROBE_SUGGESTION", {}).items():
        # A comment: it is offered to the owner, and the script is theirs to write.
        print(f"# suggested probe: --set probes.{probe}={json.dumps(command)}")
    return 0


# ---------------------------------------------------------------- proof and verify index

def proofs(r: Run) -> list[dict]:
    path = r.dir / "verify" / "proofs.jsonl"
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()] if path.exists() else []


def proofs_on_build(r: Run) -> tuple[dict, dict]:
    """Latest device-result row and latest companion row for each item on this build.

    A companion is an e2e proof beside a device item. It does not replace that item's result.
    """
    build = r.build_id()
    latest, companions = {}, {}
    for p in proofs(r):
        if p.get("build") != build:
            continue
        if p.get("companion"):
            companions[p["item"]] = p
        else:
            latest[p["item"]] = p
    return latest, companions


def selection(cmd: str) -> tuple:
    """What a proof command selects: its test selectors when it has them, else its words."""
    try:
        words = shlex.split(cmd)
    except ValueError:
        words = cmd.split()
    picked = set()
    for i, word in enumerate(words):
        m = re.match(r"-(only|skip)-testing(?::(.*))?$", word)
        if m:
            target = m.group(2) or (words[i + 1] if i + 1 < len(words) else "")
            picked.add(f"{m.group(1)}:{target}")
    # In a chain of commands the selectors speak for one link only, so compare every word.
    if picked and not {"&&", "||", ";"} & set(words):
        return ("selectors", words[0], *sorted(picked))
    return ("words", *words)


def item_with_same_selection(r: Run, item: str, cmd: str) -> str:
    """The other item whose current proof on this build selects what `cmd` selects, or ""."""
    wanted = selection(cmd)
    for rows in proofs_on_build(r):
        for other, row in rows.items():
            if other != item and row.get("cmd") and selection(row["cmd"]) == wanted:
                return other
    return ""


_NUMBERS = r"(\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*)"
# `path:3`, `path:3-7` or `path:3,9`; backticks allow a path with spaces.
CITATION = re.compile(rf"`([^`\n]+):{_NUMBERS}`|([^\s`'\"()\[\]<>,;:=]+):{_NUMBERS}")


def find_citations(root: Path, note: str) -> tuple[list[dict], list[str]]:
    """The `path:line` citations in a text: those in the built tree (with the line), and those that are not."""
    cites, missing = [], []
    for m in CITATION.finditer(note):
        rel, numbers = m.group(1) or m.group(3), m.group(2) or m.group(4)
        path = root / rel
        # A port, a ratio, a time or a URL is not a path: want a lettered suffix,
        # a slash beside some letter, or a real file.
        looks_like_path = (re.search(r"\.\w*[A-Za-z]\w*$", rel)
                           or ("/" in rel and re.search("[A-Za-z]", rel)))
        if "//" in rel or not (looks_like_path or path.is_file()):
            continue
        # The build is the tree a commit would take, so an ignored file is not in it.
        in_tree = bool(path.is_file() and path.resolve().is_relative_to(root.resolve())
                       and git(root, "--literal-pathspecs", "ls-files", "-co", "--exclude-standard",
                               "--", rel, check=False))
        lines = path.read_text(errors="replace").split("\n") if in_tree else []
        if lines and lines[-1] == "":
            lines.pop()
        for part in numbers.split(","):
            first, _, last = part.partition("-")
            start, end = int(first), int(last or first)
            if not 1 <= start <= end <= len(lines):
                missing.append(f"{rel}:{part}")
                continue
            cites += [{"path": rel, "line": n, "text": lines[n - 1].rstrip("\r")}
                      for n in range(start, end + 1)]
    return cites, missing


def cited_lines(root: Path, note: str) -> list[dict]:
    """Every `path:line` in a static proof's note, with that line's text from the built tree."""
    cites, missing = find_citations(root, note)
    if missing:
        raise Fail(f"not in this build: {', '.join(missing)} (cite paths from the repo root)")
    if not cites:
        raise Fail("a [static] pass needs --note citing what you read as path:line")
    return cites


def cmd_prove(a) -> int:
    r = Run(a.key).require()
    problem = claimed_sim_problem(r)
    if problem:
        raise Fail(problem)
    if a.forward_port:
        return forward_port.prove(a, sys.modules[__name__])
    items = {i["id"]: i for i in parse_intent(r.dir / "intent.md")}
    if a.item not in items:
        raise Usage(f"{a.item} is not an acceptance item in intent.md ({', '.join(items)})")
    planned = items[a.item]["method"]
    companion = bool(getattr(a, "companion", False))
    base_planned = planned.split(":")[0]
    base_method = a.method.split(":")[0]
    if companion:
        if base_method != "e2e":
            raise Usage("--companion records an e2e proof; pass --method e2e")
        if not a.cmd:
            raise Usage("a companion is recorded by running it: use --cmd \"<the e2e test>\"")
        if base_planned != "device":
            raise Fail(f"{a.item} is planned as [{planned}]; --companion is only for a device item")
    elif a.method != planned and a.result != "not-verified":
        raise Fail(f"{a.item} is planned as [{planned}]; a [{a.method}] proof would relabel it. "
                   f"Prove it as {planned}, or record --result not-verified with the reason.")
    if a.result == "not-verified" and not a.note:
        raise Usage("not-verified needs --note with the reason")
    if a.evidence and not Path(a.evidence).exists():
        raise Usage(f"evidence {a.evidence} does not exist")
    if a.reproduction:
        diagnosis.check_reproduction_args(sys.modules[__name__], r, a, base_method)
    build = r.build_id()
    result, evidence = a.result, a.evidence or ""
    ad = adapter(r)
    redact = adapter_redact(ad, r)
    scrub = redact or (lambda text: text)
    stored_cmd = a.cmd or ""
    class_note, capped = "", None
    cites = []
    deployed, unseen = None, ""
    # With --cmd the run may turn into a pass, so its citations are checked before it starts.
    if base_method == "static" and (a.cmd or result == "pass"):
        cites = cited_lines(r.root, a.note or "")
    if a.cmd:
        if result == "not-verified":
            raise Usage("--cmd decides the result itself; drop --result not-verified")
        blocked = r.state().get(f"blocked_item_{a.item}", "")
        if blocked:
            print(f"BLOCKED {a.item}: {blocked}")
            return 1
        regex = r.config["commands"].get("tests_ran_regex", "") if base_method in ("unit", "e2e") else ""
        name = f"{a.item}-companion-{build[:12]}.log" if companion else f"{a.item}-{build[:12]}.log"
        log = r.dir / "verify" / name
        expanded = expand(a.cmd, r)
        twin = item_with_same_selection(r, a.item, scrub(expanded))
        if twin:
            raise Fail(f"{twin} is already proven by this command on build {build[:12]}; "
                       f"give {a.item} a command that selects its own test")
        if a.reproduction:  # deployed first, so a simulator is left holding this run's build
            before = r.dir / "verify" / f"{a.item}-deployed-on-{build[:12]}.log"
            deployed, unseen = diagnosis.run_on_deployed(
                sys.modules[__name__], r, a, before, regex, ad, METHOD_STEP[base_method], redact)
        res = run_command(expanded, r.root, log, regex, ad.count_tests, redact=redact)
        evidence = str(log)
        stored_cmd = scrub(res["cmd"])
        if base_method in ("unit", "e2e"):
            where = f"{a.item} companion" if companion else a.item
            observe_flaky(r, ad, where, scrub(a.cmd), res, build)
        step = METHOD_STEP.get(base_method, "test")
        if res["exit"] == 0:
            result = "pass"
            reset_failure(r, step)
        else:
            output = log.read_text()
            line = failure_evidence(output, res.get("why", ""))
            klass = classify_failure(ad, step, output, r)
            blocked_name = f"item_{a.item}" if klass == "ENV_BLOCKED" else ""
            count, kind = apply_failure(r, klass, step, line, blocked_name)
            class_note = f"{klass} {count}" + (" free" if kind == "free" else "")
            if klass == "UNVERIFIABLE":
                result = "not-verified"
                a.note = line
            else:
                result = "fail"
                if "why" in res:
                    a.note = res["why"]
                elif not a.note:
                    a.note = line
            if kind == "capped":
                capped = (klass, count, line)
    elif result is None:
        raise Usage("give --cmd (the run decides pass/fail) or --result")
    elif result == "pass":
        if base_method in CMD_METHODS:
            raise Fail(f"a [{base_method}] pass is recorded by running it: use --cmd \"<the test or call>\"")
        if base_method in EVIDENCE_METHODS and not evidence:
            raise Fail(f"a [{base_method}] pass needs --evidence (screenshot, UI dump, or log)")
    if unseen and result == "pass":
        result, a.note = "not-verified", unseen
    note = scrub(a.note) if a.note else ""
    row = {"item": a.item, "method": a.method, "result": result, "build": build,
           "evidence": evidence, "note": note, "cmd": stored_cmd, "at": now()}
    if companion:
        row["companion"] = True
    if a.reproduction:
        row["reproduction"] = True
    if deployed:
        row["deployed"] = deployed
    if cites:
        row["cites"] = [{**c, "text": scrub(c["text"])} for c in cites]
    with (r.dir / "verify" / "proofs.jsonl").open("a") as f:
        f.write(json.dumps(row) + "\n")
    shown = f"{a.item} companion {result}" if companion else f"{a.item} {result}"
    print(f"PROOF {shown} [{a.method}] on {build[:12]}{' · ' + note if note else ''}"
          f"{' · ' + class_note if class_note else ''}{' → ' + evidence if evidence else ''}")
    if deployed:
        carried = f" with {', '.join(deployed['carried'])}" if deployed["carried"] else ""
        seen = failure_evidence(Path(deployed["log"]).read_text())
        print(f"DEPLOYED {deployed['sha'][:12]} exit {deployed['exit']}{carried} · {seen} → {deployed['log']}")
    if capped:
        write_needs_you(r, *capped)
        return 3
    return 0 if result != "fail" else 1


def verify_problems(r: Run) -> tuple[list[str], list[str], list[dict]]:
    """(problems, lines of INDEX.md, item rows)."""
    intent_path = r.dir / "intent.md"
    items = parse_intent(intent_path)
    text = intent_path.read_text()
    c = r.contract()
    waivers = contract_waivers(c["text"]) if c else {}
    unquoted = unquoted_waiver_ids(c["text"]) if c else set()
    build = r.build_id()
    latest, companions = proofs_on_build(r)
    problems, rows = [], []
    if c and c["acceptance"] and len(c["acceptance"]) != len(items):
        problems.append(f"contract has {len(c['acceptance'])} acceptance items, intent.md has {len(items)}")
    for it in items:
        p = latest.get(it["id"])
        if not p:
            state = "MISSING"
            problems.append(f"{it['id']}: no proof on build {build[:12]}")
        elif p["result"] == "fail":
            state = "FAIL"
            problems.append(f"{it['id']}: proof failed ({p['note'] or p['evidence']})")
        elif p["result"] == "not-verified":
            if proof_is_waived(it, p, waivers):
                state = "WAIVED"
            else:
                state = f"not verified: {p['note']}"
                if it["id"] in unquoted:
                    problems.append(
                        f"{it['id']}: waiver under ## Waivers needs the owner's words in double quotes")
                elif it["risk"]:
                    problems.append(f"{it['id']}: a risk item not verified needs an owner waiver under ## Waivers")
        else:
            state = "PASS"
            if it["risk"] and p["method"].split(":")[0] == "static":
                problems.append(f"{it['id']}: a risk item needs a non-static proof")
        rows.append({**it, "state": state, "proof": p})
    problems += declaration_problems(text, items, latest, waivers)
    lines = [f"# {r.key} — final state · by item", "", f"Build `{build[:12]}`", "",
             "| Item | Method | State | Evidence | What |", "|---|---|---|---|---|"]
    for row in rows:
        ev = (row["proof"] or {}).get("evidence", "")
        ran = (row["proof"] or {}).get("deployed")
        if ran:
            ev = f"{ev} · deployed {ran['log']}"
        comp = companions.get(row["id"])
        if comp:
            mark = f"companion {comp['result']}"
            ev = f"{ev} · {mark}" if ev else mark
        label = ""
        if row.get("areas"):
            label = " (" + ", ".join(f"risk:{area}" for area in row["areas"]) + ")"
        lines.append(f"| {row['id']}{label} | {row['method']} | {row['state']} | {ev} | {row['text']} |")
    return problems, lines, rows


def cmd_verify_index(a) -> int:
    r = Run(a.key).require()
    problems, lines, _ = verify_problems(r)
    (r.dir / "verify" / "INDEX.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    if problems:
        print("\nNOT COMPLETE:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    print("\nCOMPLETE")
    return 0


# ---------------------------------------------------------------- review

def reviews_path(r: Run) -> Path:
    return r.dir / "reports" / "reviews.json"


def load_reviews(r: Run) -> list[dict]:
    p = reviews_path(r)
    return json.loads(p.read_text()) if p.exists() else []


def known_checks(main: Path) -> set[str]:
    p = main / ".harness" / "review-checks.md"
    return set(re.findall(r"\bRC-\d+\b", p.read_text())) if p.exists() else set()


def recorded_exemptions(r: Run, raw, kind: str) -> list[dict]:
    """Plan-review reasons that no simulator test can drive a device item."""
    if not isinstance(raw, list):
        raise Usage("exemptions must be a list")
    if kind != "plan":
        raise Usage("exemptions belong on a plan review")
    items = {it["id"]: it for it in parse_intent(r.dir / "intent.md")}
    kept = []
    for k, ex in enumerate(raw, 1):
        if not isinstance(ex, dict):
            raise Usage(f"exemption {k}: needs an item and a reason")
        item = ex.get("item")
        shown = item.strip() if isinstance(item, str) else ""
        if not shown or shown not in items:
            raise Usage(f"{shown or f'exemption {k}'} is not an acceptance item")
        if items[shown]["method"].split(":")[0] != "device":
            raise Usage(f"{shown} is not a device item; an exemption is only for a device item "
                        "no simulator test can drive")
        reason = ex.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise Usage(f"exemption {k}: reason must say why no simulator test can drive {shown}")
        kept.append({"item": shown, "reason": reason.strip()})
    return kept


def simulator_exemptions(r: Run) -> dict[str, str]:
    """Item id → why no simulator test can drive it, from the latest plan review.

    An earlier exemption does not survive a later plan review that drops it.
    """
    plans = [rv for rv in load_reviews(r) if rv.get("kind") == "plan"]
    if not plans:
        return {}
    raw = plans[-1].get("exemptions") or []
    if not isinstance(raw, list):
        return {}
    found = {}
    for ex in raw:
        if not isinstance(ex, dict):
            continue
        item = ex.get("item") if isinstance(ex.get("item"), str) else ""
        reason = ex.get("reason") if isinstance(ex.get("reason"), str) else ""
        if item and reason.strip():
            found[item] = reason.strip()
    return found


def companion_problems(r: Run) -> list[str]:
    """A not-verified device item needs a passing e2e companion, or a recorded exemption."""
    latest, companions = proofs_on_build(r)
    exempt = simulator_exemptions(r)
    problems = []
    for it in parse_intent(r.dir / "intent.md"):
        if it["method"].split(":")[0] != "device":
            continue
        proof = latest.get(it["id"])
        if not proof or proof.get("result") != "not-verified":
            continue
        comp = companions.get(it["id"])
        if comp and comp.get("result") == "pass":
            continue
        if exempt.get(it["id"]):
            continue
        problems.append(
            f"{it['id']}: a device item not verified needs a passing e2e companion "
            "(prove --method e2e --companion), or a plan-review exemption that no simulator test can drive it")
    return problems


def migration_problems(r: Run) -> list[str]:
    """A run that touches migration proves the upgrade path by test, or says why it could not."""
    if "migration" not in r.state().get("lane_touches", "").split(","):
        return []
    tagged = [it for it in parse_intent(r.dir / "intent.md") if it["migration"]]
    if not tagged:
        return ["the lane touches migration: tag the item that proves the upgrade path "
                "`migration`, as in `[unit, migration]`"]
    latest, _ = proofs_on_build(r)
    problems = []
    for it in tagged:
        proof = latest.get(it["id"])
        if proof and proof["result"] == "not-verified" and proof.get("note", "").strip():
            continue
        if proof and proof["result"] == "pass" and proof["method"] in ("unit", "e2e"):
            continue
        got = f"{proof['method']} {proof['result']}" if proof else "no proof"
        problems.append(f"{it['id']}: a migration item needs a passing unit or e2e proof of the upgrade "
                        f"path, or not-verified with the reason (got {got})")
    return problems


def cmd_review(a) -> int:
    r = Run(a.key).require()
    reviews = load_reviews(r)
    if a.action == "record":
        data = json.loads(Path(a.file).read_text())
        kind = data.get("kind")
        if kind not in ("plan", "diagnosis", "code", "fresh", "security"):
            raise Usage("review kind must be plan | diagnosis | code | fresh | security")
        if kind == "diagnosis" and not (diagnosis.investigates(r.state()) and (r.dir / "diagnosis.md").exists()):
            raise Usage("a diagnosis review needs an investigate run with a diagnosis.md")
        head = r.head()
        if kind in review_rounds.CHAINED and data.get("head") != head:
            raise Fail(f"review covers {str(data.get('head'))[:12]}, but HEAD is {head[:12]}: re-review HEAD")
        state = r.state()
        base = state.get("base_sha", "")
        start_problem = review_rounds.start_problem(kind, data, reviews, base)
        if start_problem:
            raise Fail(start_problem)
        cap_head = state.get("review_cap_head") or ""
        kinds = review_rounds.required(
            state.get("lane"), security=bool(review_rounds.security_triggers(sys.modules[__name__], r)))
        if (cap_head and kind in kinds
                and not review_rounds.same_commit(str(data.get("head") or ""), cap_head)
                and state.get("review_extra") != "1"):
            raise Fail("round cap: the owner has not allowed another round")
        exemptions = recorded_exemptions(r, data["exemptions"], kind) if "exemptions" in data else None
        checks, n, raised = known_checks(r.main), len(reviews) + 1, []
        findings = []
        for k, f in enumerate(data.get("findings", []), 1):
            sev = f.get("severity")
            if sev not in SEVERITIES:
                raise Usage(f"finding {k}: severity must be one of {SEVERITIES}")
            if "tags" in f:
                raw = f["tags"]
                if not isinstance(raw, list) or any(not isinstance(t, str) or not t.strip() for t in raw):
                    raise Usage(f"finding {k}: tags must be a list of non-empty strings")
                tags = [t.strip() for t in raw]
                f = {**f, "tags": tags}
            else:
                tags = []
            if "data-integrity" in tags and sev not in ("P1", "P2"):
                raise Fail(
                    f"finding {k} tagged data-integrity is {sev}; "
                    "a wrong amount, date or record is at least P2")
            if kind in ("code", "fresh", "security"):
                origin, origin_err = review_rounds.finding_origin(f)
                if origin_err:
                    raise Usage(f"finding {k}: {origin_err}")
                instances, inst_err = review_rounds.finding_instances(f)
                if inst_err:
                    raise Usage(f"finding {k}: {inst_err}")
                if origin == "pre-existing":
                    spots = [(str(f.get("file") or ""), f.get("line"))]
                    spots += [(item["file"], item["line"]) for item in instances or []]
                    for path, line_no in spots:
                        problem = pre_existing_line(r, path, line_no)
                        if problem:
                            raise Fail(f"finding {k}: {problem}")
                f = {**f, "origin": origin}
                if instances is not None:
                    f = {**f, "instances": instances}
            else:
                f = {key: value for key, value in f.items() if key not in ("origin", "instances")}
            cited = f.get("check") or ""
            if cited in checks and sev == "P3":
                raised.append(f"R{n}-F{k}")
                sev = "P2"
            findings.append({**f, "id": f"R{n}-F{k}", "severity": sev, "status": "open",
                             "raised": f"R{n}-F{k}" in raised})
        entry = {"n": n, "kind": kind, "head": data.get("head", head), "at": now(),
                 "file": str(Path(a.file).resolve()), "findings": findings}
        named = str(data.get("from") or "").strip() if kind in review_rounds.CHAINED and "from" in data else ""
        if named:
            entry["from"] = review_rounds.canon_start(named, review_rounds.covered_through(reviews, kind, base))
        if exemptions is not None:
            entry["exemptions"] = exemptions
        if kind == "diagnosis":
            entry["diagnosis"] = diagnosis.fingerprint(r)
        reviews.append(entry)
        reviews_path(r).write_text(json.dumps(reviews, indent=2))
        counts = {s: sum(f["severity"] == s for f in findings) for s in SEVERITIES}
        r.journal("found", f"review R{n} ({kind}) P1={counts['P1']} P2={counts['P2']} P3={counts['P3']}")
        print(f"RECORDED R{n} {kind} " + " ".join(f"{s}={c}" for s, c in counts.items()))
        for ex in exemptions or []:
            print(f"EXEMPT {ex['item']}: {ex['reason']}")
        if raised:
            print(f"LESSON FLOOR raised to P2: {', '.join(raised)}")
        counted = review_rounds.since_reset(reviews, state)
        if kind in kinds and review_rounds.round_complete(counted, kinds, head):
            number = review_rounds.round_count(counted, kinds, base)
            if number >= 3 and review_rounds.open_blocking(reviews):
                return apply_round_cap(r, reviews, number)
            if state.get("review_extra") == "1":
                r.set(review_cap_head="", review_cap_round="", review_extra="")
        return 0
    if a.action == "resolve":
        if a.how == "fixed" and a.reason:
            raise Usage("marking a finding fixed takes no --reason")
        if a.how == "rejected" and not a.note:
            raise Usage("rejecting a finding needs --note with the reason")
        if a.how == "rejected" and a.reason not in REJECTION_REASONS:
            raise Usage("rejecting a finding needs --reason wrong, intentional or not-worth-it")
        for rv in reviews:
            for f in rv["findings"]:
                if f["id"] == a.finding:
                    f["status"], f["resolution"] = a.how, a.note or ""
                    if a.how == "rejected":
                        f["reason"] = a.reason
                    reviews_path(r).write_text(json.dumps(reviews, indent=2))
                    r.journal("fixed" if a.how == "fixed" else "decided",
                              f"{a.finding} {a.how} {a.reason or ''} {a.note or ''}".strip())
                    print(f"{a.finding} {a.how}" + (f" {a.reason}" if a.reason else ""))
                    return 0
        raise Usage(f"no finding {a.finding}")
    problems = review_problems(r, reviews)
    base = r.state().get("base_sha", "")
    triggers = review_rounds.security_triggers(sys.modules[__name__], r)
    for line in review_rounds.status_lines(
            reviews, review_rounds.required(r.state().get("lane"), security=bool(triggers)),
            base, r.head(), triggers):
        print(line)
    for rv in reviews:
        opened = [f for f in rv["findings"] if f["status"] == "open"]
        shown = []
        for f in opened:
            also = "".join(f" {i['file']}:{i['line']}" for i in f.get("instances") or [])
            shown.append(f"{f['id']}({f['severity']}){also}")
        print(f"R{rv['n']} {rv['kind']} @{rv['head'][:12]} open: " + (", ".join(shown) or "none"))
    if problems:
        print("NOT CLEAR:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    print("CLEAR")
    return 0


def pre_existing_line(r: Run, path: str, line) -> str | None:
    """Why a pre-existing tag is refused, or None when the line was already there."""
    rel = Path(path)
    if not path or rel.is_absolute() or ".." in rel.parts or isinstance(line, bool) or not isinstance(line, int):
        return "that line does not exist at HEAD"
    shown = run(["git", "-C", str(r.root), "show", f"HEAD:{path}"], check=False)
    if shown.returncode != 0:
        return "that line does not exist at HEAD"
    text = shown.stdout.splitlines()
    if line < 1 or line > len(text):
        return "that line does not exist at HEAD"
    remote = r.config["repo"]["remote"]
    base = r.state().get("base", "main")
    since = git(r.root, "merge-base", "HEAD", f"{remote}/{base}", check=False) or r.state().get("base_sha", "")
    diff = git(r.root, "diff", "-U0", "--no-renames", since, "HEAD", "--", path)
    if review_rounds.added_or_changed(diff, line):
        return "the run added or changed that line"
    return None


def review_problems(r: Run, reviews: list[dict] | None = None) -> list[str]:
    reviews = load_reviews(r) if reviews is None else reviews
    state = r.state()
    lane, head, problems = state.get("lane"), r.head(), []
    base = state.get("base_sha", "")
    code = [rv for rv in reviews if rv["kind"] in ("code", "fresh")]
    if not any(rv["head"] == head for rv in code):
        problems.append(f"no code review covers HEAD {head[:12]}")
    triggers = review_rounds.security_triggers(sys.modules[__name__], r)
    problems += review_rounds.behind_lines(
        reviews, review_rounds.required(lane, security=bool(triggers)), base, head, triggers)
    if lane == "full":
        for kind in ("plan", "code", "fresh"):
            if not any(rv["kind"] == kind for rv in reviews):
                problems.append(f"full lane needs a {kind} review")
    for f in review_rounds.open_blocking(reviews):
        problems.append(f"{f['id']} {f['severity']} open: {f.get('summary', '')}")
    return problems


# ---------------------------------------------------------------- handoff

def handoff_problems(r: Run) -> list[str]:
    path = r.dir / "handoff.md"
    if not path.exists():
        return [f"missing {path}"]
    sec = sections(path.read_text())
    problems = []
    if "needs you" not in sec:
        problems.append("missing `## Needs you`")
    if "decided for you" not in sec:
        problems.append("missing `## Decided for you`")
    needs = [l.strip() for l in sec.get("needs you", "").splitlines() if l.strip()]
    if needs == [NOTHING_LINE]:
        pass
    elif not needs:
        problems.append(f"`## Needs you` is empty: write the items, or exactly '{NOTHING_LINE}'")
    else:
        for l in needs:
            body = l.lstrip("-*0123456789. ").strip()
            if l == NOTHING_LINE:
                problems.append("'Nothing needs you' cannot sit beside items")
            elif not body.startswith(NEEDS_TAGS):
                problems.append(f"Needs-you item without a {'/'.join(NEEDS_TAGS)} tag: {l[:60]}")
            elif re.search(r"confirm (my|the|this) recommendation|do you agree|let me know", body, re.I):
                problems.append(f"'confirm my recommendation' is not a Needs-you item; decide it: {l[:60]}")
            elif len(body) < 25:
                problems.append(f"Needs-you item too short to carry its context: {l[:60]}")
    for l in sec.get("decided for you", "").splitlines():
        if l.strip().endswith("?"):
            problems.append(f"Decided-for-you holds statements, not questions: {l.strip()[:60]}")
    if int(r.state().get("size_counted") or 0) > 1000:
        decided = sec.get("decided for you", "")
        if not re.search(r"over 1,?000 lines", decided, re.I) or "split" not in decided.lower():
            problems.append("## Decided for you must say the PR is over 1,000 lines and why it was not split")
    text = path.read_text()
    checks = r.dir / "verify" / "checks.json"
    if checks.exists():
        red = [c["name"] for c in json.loads(checks.read_text())["results"] if c.get("known_red")]
        if red and "known-red" not in text.lower():
            problems.append(f"checks passed as known-red ({', '.join(red)}): say so in the handoff")
    try:
        _, _, rows = verify_problems(r)
        for row in rows:
            if row["state"] == "WAIVED":
                id_lines = [line for line in text.splitlines() if re.search(rf"\b{row['id']}\b", line)]
                if not any(re.search(r"\bWAIVED\b", line) for line in id_lines):
                    problems.append(f"{row['id']} is waived: the handoff must show it as WAIVED, not PASS")
                if any(line_says_pass(line) for line in id_lines):
                    problems.append(f"{row['id']} is waived: the handoff shows PASS; a waiver is WAIVED")
            elif row["state"].startswith("not verified"):
                if row["id"] not in text:
                    problems.append(f"{row['id']} is not verified but the handoff never mentions it")
                reason = " ".join(row["proof"].get("note", "").split()).rstrip(".")
                if row["migration"] and reason not in " ".join(text.split()):
                    problems.append(f"{row['id']} is a migration item: the handoff must give its reason: {reason}")
    except (Fail, Usage):
        pass
    problems += [f"flaky test missing from handoff: {t}"
                 for t in flaky.unnamed(text, flaky.names(r.dir))]
    problems += failure_history_problems(r, text)
    needs = sec.get("needs you", "")
    for finding in review_rounds.pre_existing_of(load_reviews(r), ("P1", "P2")):
        named = [line for line in needs.splitlines() if finding["id"] in line]
        if not any("[risk]" in line for line in named):
            problems.append(
                f"{finding['id']} is pre-existing: name it under ## Needs you as a [risk] item")
    problems += diagnosis.disclosure_problems(sys.modules[__name__], r, text)
    problems += forward_port.disclosure_problems(sys.modules[__name__], r, text)
    problems += probes.cap_disclosure_problems(r, text)
    problems += probes.pasted_problems(r, text, "the handoff")
    draft = r.dir / diagnosis.DRAFT
    if draft.exists():
        problems += probes.pasted_problems(r, draft.read_text(), diagnosis.DRAFT)
    return problems


def cmd_handoff_check(a) -> int:
    r = Run(a.key).require()
    problems = handoff_problems(r)
    if problems:
        print("HANDOFF INVALID:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    print("HANDOFF OK")
    return 0


# ---------------------------------------------------------------- PR

def pr_body_problems(r: Run, body: str, forward: bool = False) -> list[str]:
    """What a draft PR body of this run lacks. `forward`: the Forward-port's body."""
    items = forward_port.body_items(sys.modules[__name__], r) if forward else parse_intent(r.dir / "intent.md")
    sec = sections(body)
    problems = [f"PR body missing `## {s}`" for s in ("What", "Proof", "Notes") if s.lower() not in sec]
    proof = sec.get("proof", "")
    waived = waived_ids(r)
    for i in items:
        lines = [line for line in proof.splitlines() if re.search(rf"\b{i['id']}\b", line)]
        if not lines:
            problems.append(f"`## Proof` has no line for {i['id']}")
            continue
        if i["id"] not in waived:
            continue
        if not any(re.search(r"\bWAIVED\b", line) for line in lines):
            problems.append(f"`## Proof` must show {i['id']} as WAIVED")
        if any(line_says_pass(line) for line in lines):
            problems.append(f"`## Proof` shows {i['id']} as PASS; a waiver is WAIVED")
    problems += risk.problems(sys.modules[__name__], r, body)
    notes = sec.get("notes", "")
    for finding in review_rounds.pre_existing_of(load_reviews(r), ("P3",)):
        if finding["id"] not in notes:
            problems.append(f"`## Notes` must name pre-existing {finding['id']}")
    problems += [f"PR body does not name flaky test {t}" for t in flaky.unnamed(body, flaky.names(r.dir))]
    if re.search(r"(generated with|co-authored-by)", body, re.I):
        problems.append("PR body carries tool attribution; registry convention is none")
    return problems


def cmd_pr(a) -> int:
    r = Run(a.key).require()
    s = r.state()
    body_file = Path(a.body_file).expanduser().resolve()  # gh runs in the run root, not where the caller stood
    if not body_file.is_file():
        raise Usage(f"--body-file not found: {a.body_file}")
    if a.forward_port:
        return forward_port.open_pr(a, sys.modules[__name__], r, body_file)
    body = body_file.read_text()
    problems = diagnosis.build_problems(sys.modules[__name__], r)
    problems += pr_body_problems(r, body)
    problems += probes.pasted_problems(r, f"{a.title}\n{body}", "the PR title or body")
    if r.dirty():
        problems.append("worktree has uncommitted changes")
    if problems:
        print("PR REFUSED:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    if hotfix.is_hotfix(s) and not s.get("pr"):
        blocked = hotfix.settle(sys.modules[__name__], r)
        if blocked:
            print(f"PR REFUSED:\nBLOCKED by {blocked}")
            return 3
        s = r.state()
    remote = r.config["repo"]["remote"]
    git(r.root, "push", "--quiet", "-u", remote, s["branch"])
    if s.get("pr"):
        p = gh("pr", "edit", s["pr"], "--body-file", str(body_file), cwd=r.root)
        if p.returncode != 0:
            raise Usage(f"gh pr edit failed: {p.stderr.strip()}")
        print(f"PR UPDATED {s['pr']}")
        return 0
    p = gh("pr", "create", "--draft", "--base", s["base"], "--head", s["branch"],
           "--title", a.title, "--body-file", str(body_file), cwd=r.root)
    if p.returncode != 0:
        raise Usage(f"gh pr create failed: {p.stderr.strip()}")
    url = p.stdout.strip().splitlines()[-1]
    r.set(pr=url)
    r.journal("shipped", f"draft PR {url}")
    print(f"PR DRAFT {url}")
    return 0


def pr_view(r: Run) -> dict | None:
    s = r.state()
    if not s.get("pr"):
        return None
    p = gh("pr", "view", s["pr"], "--json", "isDraft,body,state,url,headRefOid", cwd=r.root)
    return json.loads(p.stdout) if p.returncode == 0 else None


# ---------------------------------------------------------------- done

def _usable_count(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def final_test_count(r: Run) -> tuple[int | None, str]:
    """Count recorded by `checks` on this fingerprint, or a problem string."""
    path = r.dir / "verify" / "checks.json"
    if not path.is_file():
        return None, "no test count for the final build"
    data = json.loads(path.read_text())
    if data.get("build") != r.build_id():
        return None, "no test count for the final build"
    for res in data.get("results", []):
        if res.get("name") != "test":
            continue
        count = _usable_count(res.get("tests_ran"))
        if count is None:
            return None, "adapter cannot count tests"
        return count, ""
    return None, "adapter cannot count tests"


def _expand_at(cmd: str, r: Run, root: Path) -> str:
    """Like expand(), but `{root}` is this worktree, not the feature one."""
    expanded = expand(cmd, r)
    feature = shlex.quote(str(r.root))
    if feature:
        expanded = expanded.replace(feature, shlex.quote(str(root)))
    return expanded


def base_test_count(r: Run) -> tuple[int | None, str]:
    """Run typecheck, then the test command, at the base commit and count it.

    iOS tests are `xcodebuild test-without-building`, so the count is only real
    after the typecheck build, the same order `checks` uses.
    """
    cmds = r.config["commands"]
    cmd = (cmds.get("test") or "").strip()
    regex = (cmds.get("tests_ran_regex") or "").strip()
    ad = adapter(r)
    counter = getattr(ad, "count_tests", None)
    if not cmd or not regex or not callable(counter):
        return None, "adapter cannot count tests"
    with worktree_at(r, r.state()["base_sha"], "count-base") as base_root:
        scrub = adapter_redact(ad, r)
        typecheck = (cmds.get("typecheck") or "").strip()
        if typecheck:
            run_command(
                _expand_at(typecheck, r, base_root), base_root,
                r.dir / "logs" / "check-typecheck-base.log", redact=scrub)
        log = r.dir / "logs" / "check-test-base.log"
        res = run_command(
            _expand_at(cmd, r, base_root), base_root, log, regex, counter, redact=scrub)
        logged = log.read_text()
    count = _usable_count(res.get("tests_ran"))
    # A crash, or a zero printed by a command that already failed, is not a real
    # zero: a fake base of zero would let every head pass. A clean exit that
    # prints zero is an empty suite. A positive count is trusted even if the
    # command failed, because those tests did run.
    matched = bool(re.findall(regex, logged))
    if count is None or (count == 0 and (not matched or res.get("raw_exit", 0) != 0)):
        return None, "adapter cannot count tests"
    return count, ""


def test_count_problems(r: Run) -> list[str]:
    """I6: the final build's test count must be at least the base commit's.

    A lower count passes only when `## Removed tests` lines, each with a reason
    and quoted in the handoff, cover the drop: a bare integer covers that many,
    a name covers one. An adapter that cannot count does not pass.
    """
    text = (r.contract() or {}).get("text") or ""
    declared = contract_section_lines(text, "removed tests")
    problems = [
        f"removed tests declared without a reason: {line}"
        for line in declared if not removal_has_reason(line)
    ]
    valid = [line for line in declared if removal_has_reason(line)]
    handoff_path = r.dir / "handoff.md"
    handoff = handoff_path.read_text() if handoff_path.is_file() else ""
    problems += [
        f"declared test removal missing from handoff: {line}"
        for line in handoff_omits(handoff, valid)
    ]
    head, problem = final_test_count(r)
    if problem:
        return problems + [problem]
    base, problem = base_test_count(r)
    if problem:
        return problems + [problem]
    if head < base:
        drop = base - head
        covered = sum(removal_covers(line) for line in valid)
        if covered < drop:
            detail = f"; declared removal covers {covered}" if valid else ""
            problems.append(f"test count {head} is below base {base}{detail}")
    else:
        for line in valid:
            print(f"WARN declared test removal but count did not drop: {line}")
    return problems


def changed_files(r: Run) -> list[str]:
    """The files this run changed, measured from the merge base with the remote base.

    From the merge base, so a merge or rebase onto a newer base does not count other
    people's files. With no merge base, from the recorded base sha.
    """
    s = r.state()
    since = git(r.root, "merge-base", "HEAD", f"{r.config['repo']['remote']}/{s['base']}", check=False)
    diff = git(r.root, "diff", "--name-only", "--no-renames", "-z", since or s["base_sha"], "HEAD")
    return [path for path in diff.split("\0") if path]


def flaky_problems(r: Run) -> list[str]:
    """A flaky test blocks only when this run added or changed its file."""
    tests = flaky.names(r.dir)
    if not tests:
        return []
    return [f"{test} is flaky and this run changed {path}: fix it"
            for test, path in flaky.changed_by_run(tests, r.root, changed_files(r))]


def report_gates(gates: list[tuple[str, list[str]]]) -> bool:
    """Print PASS/FAIL per gate. True when any failed."""
    for name, problems in gates:
        print(f"{'PASS' if not problems else 'FAIL'} {name}")
        for p in problems:
            print(f"     - {p}")
    return any(problems for _, problems in gates)


def deliver(r: Run, note: str) -> dict:
    """Mark the run delivered and return its scorecard."""
    if r.state().get("status") != "delivered":
        r.set(status="delivered", delivered=now(), waiting="", waiting_reason="", waiting_since="")
        r.journal("shipped", note)
    import learn
    return learn.write_scorecard(sys.modules[__name__], r, r.dir)


def finish_without_pr(r: Run, verdict: str, gate, gates: list, tree, questions) -> int:
    """`done` for an investigate run whose Verdict builds nothing: no checks, proofs or PR."""
    h = sys.modules[__name__]
    gate("diagnosis answered", lambda: diagnosis.answer_problems(h, r))
    gate("tree clean", tree)
    gate("no change in this repo", lambda: diagnosis.unchanged_problems(r))
    gate("no blocking question open", questions)
    gate("handoff", lambda: handoff_problems(r) + diagnosis.ending_handoff_problems(h, r, verdict))
    if report_gates(gates):
        print("NOT DONE")
        return 1
    r.set(closed_verdict=verdict)
    card = deliver(r, f"done checker passed: Verdict {verdict}, no PR")
    print(f"DONE {r.key} no PR · Verdict {verdict} · scorecard grade {card['grade']}")
    return 0


def cmd_done(a) -> int:
    r = Run(a.key).require()
    gates: list[tuple[str, list[str]]] = []

    def gate(name, fn):
        try:
            gates.append((name, fn()))
        except (Fail, Usage) as e:
            gates.append((name, [str(e)]))

    def tree():
        out = [f"uncommitted: {l}" for l in r.dirty()]
        return out + [f"main checkout dirt: {l}" for l in tripwire_new(r)]

    def checks():
        p = r.dir / "verify" / "checks.json"
        if not p.exists():
            return ["no full `checks` run recorded"]
        c = json.loads(p.read_text())
        if c["build"] != r.build_id():
            return [f"checks ran on {c['build'][:12]}, not the final tree {r.build_id()[:12]}"]
        return [] if c["ok"] else ["checks failed on the final tree"]

    def verify():
        return verify_problems(r)[0]

    def questions():
        qs = parse_clarify(clarify_path(r))
        return [f"{q['id']} blocking and {q.get('status')}" for q in qs
                if q.get("blocking") == "true" and q.get("status") != "ANSWERED"]

    def extra():
        out = []
        for cmd in r.config["done"].get("extra", []):
            p = subprocess.run(cmd, shell=True, cwd=r.root, capture_output=True, text=True)
            if p.returncode != 0:
                out.append(f"`{cmd}` exited {p.returncode}: {(p.stdout + p.stderr).strip()[-200:]}")
        return out

    def pr():
        v = pr_view(r)
        if not v:
            return ["no draft PR recorded (`harness.py pr`)"]
        out = [] if v.get("isDraft") else ["PR is not a draft"]
        if v.get("headRefOid") and v["headRefOid"] != r.head():
            out.append("PR head is not the final HEAD: push it")
        out += probes.pasted_problems(r, v.get("body", ""), "the PR body")
        return out + pr_body_problems(r, v.get("body", ""))

    ended = diagnosis.ending(r)
    if ended:
        return finish_without_pr(r, ended, gate, gates, tree, questions)
    if diagnosis.investigates(r.state()):
        gate("diagnosis gate", lambda: diagnosis.build_problems(sys.modules[__name__], r))
        gate("Reproduction", lambda: diagnosis.reproduction_problems(sys.modules[__name__], r))
    gate("tree clean", tree)
    gate("checks on final tree", checks)
    gate("test count", lambda: test_count_problems(r))
    gate("every item proven", verify)
    gate("no flaky test from this run", lambda: flaky_problems(r))
    gate("device companion", lambda: companion_problems(r))
    gate("migration upgrade proof", lambda: migration_problems(r))
    gate("review covers HEAD, no open P1/P2", lambda: review_problems(r))
    gate("no blocking question open", questions)
    gate("adapter done gates", extra)
    gate_fn = getattr(adapter(r), "done_gates", None)
    if gate_fn:
        gate(f"{r.config['adapter']['name']} adapter gates", lambda: gate_fn(r, sys.modules[__name__]))
    gate("draft PR with ## Proof", pr)
    if forward_port.owed(r.state()):
        gate("Forward-port", lambda: forward_port.done_problems(sys.modules[__name__], r))
    gate("handoff shape", lambda: handoff_problems(r))

    for test in flaky.names(r.dir):
        print(f"FLAKY {test}")
    failed = report_gates(gates)
    import learn
    draft = learn.draft_check(r.dir)
    if draft:
        print(f"RC DRAFT {r.dir / 'reports' / learn.RC_DRAFT} (owner decides: harness rc accept {r.key}, "
              f"or harness rc reject {r.key} --reason \"…\")\n{draft.rstrip()}")
    if failed:
        print("NOT DONE")
        return 1
    card = deliver(r, "done checker passed")
    print(f"DONE {r.key} {r.state().get('pr')} · scorecard grade {card['grade']}")
    owed = learn.device_owed(sys.modules[__name__], r.dir)
    if owed:
        print(f"OWED device result from the owner: {', '.join(owed)} "
              f"(harness owner {r.key} device-result <item> pass|fail --note \"…\")")
    due = learn.retro_due_line(r.main)
    if due:
        print(due)
    return 0


# ---------------------------------------------------------------- cleanup

def cmd_cleanup(a) -> int:
    r = Run(a.key).require()
    s = r.state()
    v = pr_view(r)
    pr_state = (v or {}).get("state", "NONE")
    # An investigate run without a PR has nothing to merge. It must be over, with nothing committed:
    # delivered, or stopped on a Verdict that owes no handoff (`fix`, or none yet).
    ended_without_pr = (
        diagnosis.investigates(s) and not s.get("pr")
        and (s.get("status") == "delivered" or (s.get("status") == "stopped" and diagnosis.ending(r) in ("", "fix")))
        and not diagnosis.unchanged_problems(r))
    if not ended_without_pr and pr_state != "MERGED" and not (a.closed and pr_state == "CLOSED"):
        raise Fail(f"PR state is {pr_state}: cleanup runs after merge (or pass --closed for a closed PR)")
    port_problems = forward_port.cleanup_problems(sys.modules[__name__], r, a.closed)
    if port_problems:
        raise Fail("; ".join(port_problems))
    root = Path(s["worktree"])
    cleanup_fn = getattr(adapter(r), "cleanup", None)
    if cleanup_fn:
        for line in cleanup_fn(r, sys.modules[__name__]):
            print(line)
    if root.exists():
        if r.dirty():
            raise Fail(f"worktree {root} has uncommitted changes: look before removing")
        git(r.main, "worktree", "remove", str(root))
    git(r.main, "branch", "-D", s["branch"], check=False)
    forward_port.cleanup(sys.modules[__name__], r)
    git(r.main, "worktree", "prune")
    r.set(status="cleaned")
    r.journal("cleaned", f"PR {pr_state}; worktree and branch removed")
    import learn
    learn.write_scorecard(sys.modules[__name__], r, r.dir)
    archive = r.main / "task" / "_archive" / r.key
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive.exists():
        archive = archive.with_name(f"{r.key}-{dt.datetime.now():%Y%m%d%H%M%S}")
    shutil.move(str(r.dir), str(archive))
    print(f"CLEANED {r.key} → {archive}")
    return 0


# ---------------------------------------------------------------- CLI

def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="harness.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="create (or resume) the run folder and worktree")
    s.add_argument("ticket", nargs="?")
    s.add_argument("--adhoc", help="kebab-case slug for work without a ticket")
    s.add_argument("--hub", help="hub task slug whose spec this run reads")
    s.add_argument("--contract", help="path to the ticket contract file")
    s.add_argument("--unattended", action="store_true")
    s.add_argument("--investigate", action="store_true",
                   help="start from an Incident: phase 0 writes a Diagnosis, then the owner says go")
    s.add_argument("--deployed", metavar="REF",
                   help="investigate runs: the ref deployed to production (wins over [release] deployed_ref_cmd)")
    s.add_argument("--release-branch", metavar="BRANCH",
                   help="with an investigate run: the existing remote branch a Hotfix PR targets")
    s.add_argument("--no-reality-check", action="store_true",
                   help="skip the ## Repo reality check and record the override in the journal")
    s.add_argument("--take-over", action="store_true",
                   help="replace a live holder and record the handover in the journal")
    s.set_defaults(fn=cmd_init)

    def keyed(name, fn, help_):
        s = sub.add_parser(name, help=help_)
        s.add_argument("key", help="run key: the ticket id, or adhoc-<slug>")
        s.set_defaults(fn=fn)
        return s

    s = keyed("state", cmd_state, "print or set flat state.yaml values")
    s.add_argument("--get")
    s.add_argument("--json", action="store_true", help="status, waiting, waiting_reason, pr, done as one JSON line")
    s.add_argument("--set", nargs="+", metavar="KEY=VALUE")

    s = keyed("note", cmd_note, "append a dated journal entry")
    s.add_argument("kind", choices=["found", "decided", "blocked", "fixed", "shipped"])
    s.add_argument("text", nargs="+")

    s = keyed("wait", cmd_wait, "record a stop for the owner or the hub (exit 3), or clear it")
    s.add_argument("who", choices=["owner", "clarify", "clear"])
    s.add_argument("reason", nargs="?")

    keyed("intent", cmd_intent, "check intent.md: risk areas, tags, and 2-6 acceptance items")

    s = keyed("lane", cmd_lane, "consequence test: decide quick or full")
    s.add_argument("--touches", nargs="+", metavar="CATEGORY",
                   help="consequence categories, as a comma list or as separate words; put the run key before this flag")
    s.add_argument("--modules", type=int, default=1, help="how many modules the change spans")
    s.add_argument("--open-questions", type=int, default=0)
    s.add_argument("--escalate", help="move a quick run to full, with the reason")

    s = keyed("clarify", cmd_clarify, "park a question, record an answer, or check for blocking ones (exit 3)")
    s.add_argument("action", choices=["ask", "status", "answer"])
    s.add_argument("qid", nargs="?", help="question id for answer, such as Q1")
    s.add_argument("text", nargs="?", help="the answer, one line")
    s.add_argument("--context")
    s.add_argument("--options")
    s.add_argument("--blocking", action="store_true")
    s.add_argument("--assumed")
    s.add_argument("--stage", default="work")
    s.add_argument("--by", help="who answered")
    s.add_argument("--source", choices=["session", "linear", "telegram"],
                   help="where the answer came from")
    s.add_argument("--replace", action="store_true",
                   help="replace an answer; the journal keeps the old text")

    s = keyed("tripwire", cmd_tripwire, "snapshot or check the main checkout for stray edits")
    s.add_argument("action", choices=["snapshot", "check"])

    s = keyed("checks", cmd_checks, "run the adapter's typecheck/lint/test in the worktree")
    s.add_argument("--files", nargs="*", help="focused run on these files (not recorded as final)")
    s.add_argument("--baseline", action="store_true",
                   help="re-run failing commands on base; identical failures count as known-red")

    s = sub.add_parser("detect", help="suggest [commands] for this repo from its manifests")
    s.add_argument("--adapter", help="adapter to detect with (default: config, else generic)")
    s.set_defaults(fn=cmd_detect)

    s = keyed("prove", cmd_prove, "record one proof for one acceptance item on the current build")
    s.add_argument("item")
    s.add_argument("--method", required=True)
    s.add_argument("--companion", action="store_true",
                   help="record an e2e companion on a device item, separate from its device result")
    s.add_argument("--cmd", help="run this in ROOT; its exit code decides pass/fail (required for unit/e2e/api passes)")
    s.add_argument("--forward-port", action="store_true",
                   help="with --reproduction: prove it on a Hotfix's Forward-port, red on main before it")
    s.add_argument("--reproduction", action="store_true",
                   help="investigate runs: --cmd must fail on the deployed ref and pass on this tree")
    s.add_argument("--result", choices=["pass", "fail", "not-verified"])
    s.add_argument("--evidence")
    s.add_argument("--note")

    keyed("verify-index", cmd_verify_index, "render verify/INDEX.md; exit 1 until every item is proven")

    s = keyed("review", cmd_review, "record a review, resolve a finding, or check review status")
    s.add_argument("action", choices=["record", "resolve", "status"])
    s.add_argument("finding", nargs="?")
    s.add_argument("--file", help="findings JSON written by the reviewer (record)")
    s.add_argument("--how", choices=["fixed", "rejected"])
    s.add_argument("--reason", choices=REJECTION_REASONS,
                   help="why a rejected finding is not a fix: wrong, intentional or not-worth-it")
    s.add_argument("--note")

    keyed("handoff-check", cmd_handoff_check, "validate handoff.md")

    s = keyed("pr", cmd_pr, "push the branch and open (or update) the draft PR")
    s.add_argument("--title", required=True)
    s.add_argument("--body-file", required=True)
    s.add_argument("--forward-port", action="store_true",
                   help="open the second draft PR, from a Hotfix's Forward-port onto main")

    keyed("done", cmd_done, "the done checker: exit 0 only when the run is finished")

    import bootstrap
    from adapters import api, ios
    import learn
    bootstrap.register(sub, sys.modules[__name__])
    api.register(sub, sys.modules[__name__])
    ios.register(sub, sys.modules[__name__])
    learn.register(sub, sys.modules[__name__])
    diagnosis.register(sub, sys.modules[__name__])
    forward_port.register(sub, sys.modules[__name__])
    probes.register(sub, sys.modules[__name__])
    review_eval.register(sub, sys.modules[__name__])
    risk.register(sub, sys.modules[__name__])

    s = keyed("cleanup", cmd_cleanup, "after merge: remove worktree and branch, archive the run folder")
    s.add_argument("--closed", action="store_true", help="also clean up when the PR was closed unmerged")
    return p


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    if getattr(a, "key", None) and TICKET_RE.match(a.key):
        a.key = a.key.upper()
    if a.cmd == "review":
        if a.action == "record" and not a.file:
            raise SystemExit("review record needs --file")
        if a.action == "resolve" and not (a.finding and a.how):
            raise SystemExit("review resolve needs <finding> and --how")
    try:
        holder_key = getattr(a, "key", None)
        if holder_key and touch_holder(holder_key):
            start_heartbeat(holder_key)
        try:
            return a.fn(a)
        finally:
            if holder_key:
                touch_holder(holder_key)
    except Fail as e:
        print(f"FAIL {e}")
        return 1
    except Usage as e:
        print(f"ERROR {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
