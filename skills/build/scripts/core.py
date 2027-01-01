"""The core library: git, config, the run folder and its journal, time, and the two failure types.

Siblings and adapters import this module, never the entry script. It imports none of them: an adapter
is looked up in the registry (`adapters.REGISTRY`) when it is asked for.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import run_state
from run_state import State

if TYPE_CHECKING:
    from adapters.protocol import Adapter, Slot

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
# Each Proof method, and whether the Verifier can replay it on the PR head. The rest need a screen someone drove,
# an armed test account or a real device: such a Proof is Run-attested.
REPLAYS = {"static": True, "unit": True, "e2e": True, "api": True, "mock": True,
           "sim": False, "tx": False, "device": False}
METHODS = set(REPLAYS)
RISK_AREAS = ("transactions", "auth", "persistence", "money", "security")
RISK_AREA_LINE = re.compile(r"(?m)^Risk areas:\s*(.*)$")
CMD_METHODS = {"unit", "e2e", "api"}          # a pass is recorded only by running the command
# With no open item: the run's claim. Only a Verification decides delivery.
NOTHING_LINE = "Nothing needs you from this run. It is claimed done, not yet verified."
NOTHING_LINES = (NOTHING_LINE, "Nothing needs you. Good to ship.")  # the second: runs claimed before 0.7.110
ACTIVE_STATUSES = {"intake", "work"}
CLAIMED = "claimed-done"              # `done` exited 0: the run's own claim, which only a Verification makes delivered
FINISHED_STATUSES = {CLAIMED, "delivered"}
APP_NOTES = ".harness/app-notes.md"  # what runs learnt about the app, kept on the owner's approval (app_notes.py)
EXCLUDES = ("task/", ".worktrees/", ".harness/doctor/", APP_NOTES)  # the core's own; `excludes()` adds the adapters'
SECRET_GLOBS = [".env", ".env.*", ".dev.vars", ".dev.vars.*", "*.pem", "*.key", "*.p12", "*.pfx",
                "*.keystore", "*.jks", "id_rsa*", "id_ed25519*", "*.secrets", "secrets.*"]
# What a secret looks like in a text, and what to call it.
SECRET_VALUES = [
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "a PEM private key"),
    (r"\bAKIA[0-9A-Z]{16}\b", "an AWS access key"),
    (r"\b(sk|rk)_live_[0-9A-Za-z]{16,}", "a live API secret"),
    (r"\bxox[abprs]-[0-9A-Za-z-]{10,}", "a Slack token"),
    (r"hooks\.slack\.com/services/\S+", "a Slack webhook URL"),
    (r"\bgh[pousr]_[0-9A-Za-z]{30,}", "a GitHub token"),
    (r"(?i)\b\w*(secret|token|password|passwd|api_?key)\w*\s*[:=]\s*['\"]?[A-Za-z0-9/+_\-]{20,}", "a secret-named value"),
]
SECRET_OK = {".env.example", ".env.sample", ".env.template", ".dev.vars.example"}


def is_secret(path: str, extra: list[str] = ()) -> bool:
    name = Path(path).name
    return name not in SECRET_OK and any(fnmatch.fnmatch(name, g) for g in [*SECRET_GLOBS, *extra])

CONFIG_PATH = ".harness/config.toml"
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
    "investigate": {"max_probes": 15, "token_budget": 150000, "bisect_builds": 8},
}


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


def git_run(cwd: Path | str, *args: str, **options) -> subprocess.CompletedProcess:
    """`git -C <cwd> …` for a caller that reads the exit code or the raw output. `git()` returns the text.

    `options` go to `subprocess.run`: `env`, `input`, `timeout`, or `text=False` for bytes.
    """
    return subprocess.run(["git", "-C", str(cwd), *args], **{"capture_output": True, "text": True, **options})


def git(cwd: Path, *args: str, check: bool = True) -> str:
    p = git_run(cwd, *args)
    if check and p.returncode != 0:
        raise Usage(f"git -C {cwd} {' '.join(args)} failed: {p.stderr.strip() or p.stdout.strip()}")
    return p.stdout.strip()


def fetch(main: Path, remote: str, branch: str) -> str:
    """The remote branch's commit, freshly fetched. '' when the remote does not have it."""
    ref = f"refs/remotes/{remote}/{branch}"
    if git_run(main, "fetch", "--quiet", "--no-tags", remote, f"+refs/heads/{branch}:{ref}").returncode:
        return ""
    return git(main, "rev-parse", ref)


def default_branch(main: Path, remote: str) -> str:
    """The branch the remote itself calls its default. '' when it cannot be asked."""
    listed = git_run(main, "ls-remote", "--symref", remote, "HEAD").stdout
    found = re.search(r"(?m)^ref: refs/heads/(\S+)\s+HEAD$", listed)
    return found.group(1) if found else ""


def main_root(start: Path | None = None) -> Path:
    """The main checkout. Derived from --git-common-dir: --show-toplevel returns a worktree."""
    start = start or Path.cwd()
    p = git_run(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if p.returncode != 0:
        raise Usage(f"not inside a git repo: {start}")
    return Path(p.stdout.strip()).parent


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def gh_cmd() -> list[str]:
    return shlex.split(os.environ.get("HARNESS_GH", "gh"))


def gh(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return run([*gh_cmd(), *args], cwd=cwd)


def load_config(main: Path, check_adapter: bool = True) -> dict:
    """The repo's config over the defaults. A name no adapter has is refused, never read as generic.

    Only `doctor` and `bootstrap` pass `check_adapter=False`: they report the name, or replace it.
    """
    path = main / CONFIG_PATH
    return parse_config(path.read_text() if path.exists() else "", str(path), check_adapter)


def parse_config(text: str, where: str, check_adapter: bool = True) -> dict:
    """The same for config text from anywhere, such as a git ref. `where` names it in an error."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        for section, values in tomllib.loads(text).items():
            if not isinstance(values, dict):
                raise Usage(f"`{section}` in {where} must be a table: write it as `[{section}]`")
            cfg.setdefault(section, {}).update(values)
    except tomllib.TOMLDecodeError as e:
        raise Usage(f"{where} is not valid TOML: {e}")
    if check_adapter:
        problem = adapter_problem(adapter_name(cfg))
        if problem:
            raise Usage(f"{problem}. Fix `[adapter] name` in {where}")
    return cfg


def adapter_name(cfg: dict) -> str:
    return str((cfg.get("adapter") or {}).get("name") or "generic")


def adapter_problem(name: str) -> str:
    """Why this `[adapter] name` cannot be used, or ''."""
    from adapters import REGISTRY
    return "" if name in REGISTRY else f"unknown adapter '{name}' (one of {', '.join(REGISTRY)})"


def load_adapter(name: str) -> Adapter:
    """The adapter. One that is unknown or cannot load is an error: its gates must not vanish."""
    import adapters
    problem = adapter_problem(name)
    if problem:
        raise Usage(problem)
    try:
        return adapters.load(name)
    except Exception as e:
        raise Usage(f"adapter {name} failed to load: {type(e).__name__}: {e}")


def all_adapters() -> tuple[Adapter, ...]:
    """Every adapter in the registry, for what holds in a repo of any stack."""
    from adapters import REGISTRY
    return tuple(load_adapter(name) for name in REGISTRY)


def slots() -> tuple[Slot, ...]:
    """Every placeholder an adapter fills. A repo of another stack gets the same refusal for one it cannot fill."""
    return tuple(slot for ad in all_adapters() for slot in ad.slots)


def server_slots(cmd: str) -> list[Slot]:
    """The placeholders in `cmd` that stand for a local server's port."""
    return [slot for slot in slots() if slot.port and slot.token in cmd]


def excludes() -> list[str]:
    """What git must not see: the core's own paths and every adapter's, so a changed `[adapter] name` leaves none out."""
    return [*EXCLUDES, *(path for ad in all_adapters() for path in ad.excludes)]


# ---------------------------------------------------------------- run folder and state

STATE_WAIT = 5  # seconds. A holder needs a few milliseconds
_HELD = threading.local()  # .folders: the run folders whose state this thread holds


@contextlib.contextmanager
def hold_state(folder: Path):
    """Nobody else writes this run's state until the block ends, so what the block reads is still so when it writes.

    For a read, a check and a write only: never while a command, git, a review or the owner is waited for. Every writer
    takes it, and one block may be inside another. No other lock is taken inside it, so it cannot deadlock with one.
    It locks the folder itself, which leaves no file. A process that dies lets go; one that hangs makes this a Fail.
    """
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(folder, os.O_RDONLY)
    try:
        held, this = _HELD.__dict__.setdefault("folders", set()), os.fstat(fd)[1:3]  # inode and device
        if this in held:
            yield
            return
        until = time.monotonic() + STATE_WAIT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > until:
                    raise Fail(f"the state of {folder.name} was not written: another process has held it for "
                               f"{STATE_WAIT} seconds. Try again; if it stays so, look for a harness command that hangs") from None
                time.sleep(0.005)
        held.add(this)
        try:
            yield
        finally:
            held.discard(this)
    finally:
        os.close(fd)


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

    def state(self) -> State:
        return read_state(self.state_path) if self.exists() else State()

    def hold(self):
        """`with r.hold():` when a write depends on what the state says. See `hold_state`."""
        return hold_state(self.dir)

    def set(self, **values) -> None:
        with self.hold():
            write_state(self.state_path, self.state().update(**values))

    @property
    def root(self) -> Path:
        wt = self.state().worktree
        if not wt:
            raise Usage(f"{self.key} has no worktree in state.yaml")
        return Path(wt)

    def head(self) -> str:
        return git(self.root, "rev-parse", "HEAD")

    def dirty(self) -> list[str]:
        out = git(self.root, "status", "--porcelain")
        return [l for l in out.splitlines() if l.strip()]

    def build_fingerprint(self) -> str:
        """Fingerprint of the built tree, plus adapter inputs when the adapter provides them.

        A clean tree is ``HEAD^{tree}``. A dirty tree is hashed through a temporary index,
        so the same files match whether or not they have been committed. There is no path
        ignore list. Adapters without ``fingerprint_extra(run)`` get that tree hash unchanged.
        """
        cached = getattr(self, "_cached_build_fingerprint", None)
        if cached is not None:
            return cached
        tree = self.tree_id()
        extra = self._fingerprint_extra()
        if not extra:
            result = tree
        else:
            result = hashlib.sha256(f"{tree}\0{extra}".encode()).hexdigest()
        self._cached_build_fingerprint = result
        return result

    def tree_id(self) -> str:
        """The git tree of the files as they are, committed or not. Cached like ``build_fingerprint``."""
        if getattr(self, "_cached_tree_id", None) is None:
            self._cached_tree_id = self._tree_hash()
        return self._cached_tree_id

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
                p = git_run(self.root, *args, env=env)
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
        return str(adapter(self).fingerprint_extra(self) or "")

    def contract(self) -> dict | None:
        path = self.state().contract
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


def read_state(path: Path) -> State:
    return State(read_flat(path))


def write_state(path: Path, state: State) -> None:
    write_flat(path, state.text)


def owning_command(key: str) -> str:
    """The command that owns this state key, or '' when a run may set it with `state --set`.

    `run_state.State` names the owner of each key, and an adapter adds its own as `owned_keys`. This stops a
    fallible run early. It is not a security boundary: a run can still write the file (ADR 0007).
    """
    for patterns, command in (own for ad in all_adapters() for own in ad.owned_keys):
        if any(key == p or (p.endswith("*") and key.startswith(p[:-1])) for p in patterns):
            return command
    return run_state.owner(key)


RUN_CAP = "run cap: "  # how the reason starts when Autopilot stopped a run at its run cap
TOKEN_CAP = f"{RUN_CAP}tokens"


def wait_ended(state: State) -> dict:
    """What to write when the run's wait was answered. A Retry cap it did not answer becomes the wait again."""
    if state.waiting_cap:
        return {"waiting": "owner", "waiting_reason": f"Retry cap: {state.saved(State.waiting_cap)}", "waiting_since": now()}
    return {"waiting": "", "waiting_reason": "", "waiting_since": ""}


def release_wait(r: "Run", about: str | tuple[str, ...] = "") -> None:
    """End the wait that was just answered: see `wait_ended`.

    `about` is how the reason of that wait starts: a wait for something else stays open.
    """
    with r.hold():
        state = r.state()
        if state.waiting_reason.startswith(about):
            r.set(**wait_ended(state))
            ask_next(r)


def active_runs(main: Path) -> list[State]:
    runs = []
    for sp in sorted((main / "task").glob("*/state.yaml")):
        s = read_state(sp)
        if s.status in ACTIVE_STATUSES:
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


def insert_needs(text: str, entry: str, klass: str) -> str:
    """The handoff with one more Needs-you entry. An older entry for the same Retry cap is replaced."""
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
        if stripped in NOTHING_LINES:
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


def count_problem(where: str, n: int) -> str:
    noun = "item" if n == 1 else "items"
    return f"{where} has {n} acceptance {noun}; a run carries 2-6"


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


def proof_is_waived(it: dict, proof: dict | None, waivers: dict[str, str]) -> bool:
    return bool(it.get("risk") and proof and proof.get("result") == "not-verified" and waivers.get(it["id"]))


# ---------------------------------------------------------------- commands: run lifecycle

def ensure_excludes(main: Path) -> None:
    exclude = Path(git(main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    exclude.parent.mkdir(parents=True, exist_ok=True)
    lines = exclude.read_text().splitlines() if exclude.exists() else []
    missing = [e for e in excludes() if e not in lines]
    if missing:
        with exclude.open("a") as f:
            f.write("".join(f"{e}\n" for e in missing))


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
def worktree_at(r: Run, ref: str, label: str, notes: list | None = None, prepare: bool = True):
    """A prepared, throwaway, detached worktree of `ref` (sha, tag or branch).

    With `prepare=False` it holds the committed files and nothing else: no copied secrets, no setup.

    Lives at `.worktrees/_<label>-<key>` and is removed on the way out, however
    the block ends. A leftover from a killed run is removed first. Preparing is
    best effort: a failed setup shows in `logs/setup-<label>.log`, and in `notes` when given.
    """
    root = r.main / ".worktrees" / f"_{label}-{r.key}"
    if root.exists():
        git(r.main, "worktree", "remove", "--force", str(root))
    try:
        git(r.main, "worktree", "add", "--quiet", "--detach", str(root), ref)
        log = r.dir / "logs" / f"setup-{label}.log"
        prepared = prepare_worktree(r.main, r.config, root, log) if prepare else []
        if notes is not None:
            notes.extend(prepared)
        yield root
    finally:
        git(r.main, "worktree", "remove", "--force", str(root), check=False)
        git(r.main, "worktree", "prune", check=False)


# ---------------------------------------------------------------- clarify

def clarify_path(r: Run) -> Path:
    s, tasks = r.state(), r.config["hub"].get("tasks_dir", "")
    if s.hub_slug and tasks:
        return Path(tasks).expanduser() / s.hub_slug / "clarify" / f"{r.key}.md"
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


def add_question(r: Run, context: str, options: str, blocking: bool, assumed: str = "", stage: str = "work",
                 earlier: tuple[str, str] = ("", "")) -> str:
    """Append one `## Qn` block to the run's clarify file and return its id. A blocking one then waits on the owner in a
    run Autopilot started: see `ask_next`. `earlier` is an answer the owner gave before, and where they said it."""
    path = clarify_path(r)
    qid = f"Q{len(parse_clarify(path)) + 1}"
    block = (f"\n## {qid}\nstatus: OPEN\nblocking: {str(blocking).lower()}\n"
             f"asked: {now()} ({stage})\ncontext: {context}\noptions: {options}\n"
             + (f"earlier: {earlier[0]}\nsaid: {earlier[1]}\n" if earlier[0] else "") +
             f"assumed: {assumed}\nanswer:\nsource:\nanswered:\nanswered_by:\ncause:\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(block)
    r.journal("blocked" if blocking else "decided",
              f"{qid} {'blocking' if blocking else 'assumed: ' + assumed} → {path}")
    ask_next(r)
    return qid


def autopilot_record(main: Path, key: str) -> dict:
    """What Autopilot's Ledger has on this run, {} when it has nothing. ValueError when it cannot be read."""
    home = Path(os.environ.get("HARNESS_HOME") or Path.home() / ".harness") / "autopilot"
    try:
        if not (home / "ledger.json").exists():
            return {}
        rec = (json.loads((home / "ledger.json").read_text()).get("tickets") or {}).get(key)
        if not rec:
            return {}
        path = tomllib.loads((home / "config.toml").read_text())["repos"][rec["repo"]]["path"]
        return rec if Path(path).expanduser().resolve() == Path(main).resolve() else {}
    except KeyError:  # the repo was taken out of the config, or an adopted ticket never had one
        return rec
    except (OSError, ValueError, AttributeError, TypeError) as e:
        raise ValueError(f"Autopilot's Ledger cannot be read: {e!r}") from e


def autopilot_status(main: Path, key: str) -> str:
    """What Autopilot's Ledger says of this run, '' when it has none. `unknown` when it cannot be read."""
    try:
        rec = autopilot_record(main, key)
    except ValueError:
        return "unknown"
    return rec.get("status", "unknown") if rec else ""


def by_autopilot(r: Run) -> bool:
    """Whether Autopilot started this run and still drives it. The owner is then not in its session, so its questions
    have to reach them, and only an Owner token answers for them (ADR 0007). One they adopted, or that Autopilot gave
    up, is theirs. A Ledger that cannot be read counts as Autopilot's: nobody can say that the owner is there."""
    return autopilot_status(r.main, r.key) not in ("", "adopted", "failed", "lost", "cleaned")


def open_questions(r: Run) -> list[dict]:
    return [q for q in parse_clarify(clarify_path(r)) if q.get("blocking") == "true" and q.get("status") != "ANSWERED"]


def question_wait(q: dict) -> str:
    """The reason of the owner wait this question sets: the question itself, because that is what the owner is told."""
    return f"{q['id']}: {' '.join(q.get('context', '').split())}"


def ask_next(r: Run) -> None:
    """In a run Autopilot started, the first open blocking question becomes the owner wait, unless one is open already.

    So every command that ends a wait calls this: a question asked meanwhile is never lost.
    """
    if not open_questions(r) or not by_autopilot(r):
        return
    with r.hold():
        s, still = r.state(), open_questions(r)
        if still and s.waiting != "owner" and s.status not in ("stopped", "cleaned"):
            r.set(waiting="owner", waiting_reason=question_wait(still[0]), waiting_since=now())


# ---------------------------------------------------------------- checks (adapter commands)

def adapter(r: Run) -> Adapter:
    return load_adapter(adapter_name(r.config))


def expand(cmd: str, r: Run) -> str:
    """Fill run placeholders: {root}, and each adapter's `slots`."""
    s = r.state()
    for slot in slots():
        if slot.token in cmd:
            if not s.saved(slot.key):
                raise Usage(f"{slot.token} needs a value first: run `{slot.how}`")
            cmd = cmd.replace(slot.token, s.saved(slot.key))
    return cmd.replace("{root}", shlex.quote(s.worktree))


def adapter_redact(ad: Adapter, r: Run) -> Callable[[str], str] | None:
    """Optional adapter.redact(text, r) → scrubbed text for durable verify artifacts."""
    redact = ad.redact
    return (lambda text: redact(text, r)) if redact else None


# How a test runner says that it found nothing to run, where it prints no count.
NO_TESTS = re.compile(r"(?im)^\W*no tests? (?:ran|found|files? found)\b")
ERROR_LINE = re.compile(r"(?i)\berror\b|\bfatal\b|not found|no such|denied|cannot|unexpected")


def first_error_line(output: str, otherwise: str) -> str:
    lines = (" ".join(line.split()) for line in output.splitlines())
    return next((line[:240] for line in lines if ERROR_LINE.search(line)), otherwise)


def _judged_nothing(res: dict, regex: str, out: str) -> bool:
    """Whether the shell refused the command, or it executed no test.

    A command that fails and prints no count did judge the code: a test file that does not compile looks like that.
    """
    if res["raw_exit"] in (126, 127):  # not a program, or not there
        return True
    if res.get("tests_ran") == 0 and (res["raw_exit"] == 0 or re.search(regex, out) or NO_TESTS.search(out)):
        return True
    # Only read, never run: from its input, because an older dash runs what `-n -c` gives it.
    return res["raw_exit"] > 0 and bool(
        subprocess.run(["/bin/sh", "-n"], input=res["cmd"], capture_output=True, text=True).returncode)


def run_command(cmd: str, cwd: Path, log: Path, regex: str = "", count_tests=None, redact=None,
                env: dict | None = None) -> dict:
    """Run one shell command. A test command whose regex counts 0 tests does not pass.

    `res["did_not_run"]` is there only when the command never got to judge the code (glossary: Did not run), and is
    the first error line. This is the one place that decides it.

    When `redact` is set (API adapter), scrub auth in the log file only. `res["cmd"]`
    stays the real command so `--baseline` can re-run it; callers scrub cmd when
    writing durable JSON artifacts. `env` adds names to the environment; None removes one.
    """
    full = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}
    full = {name: value for name, value in full.items() if value is not None}
    p = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, env=full)
    out = p.stdout + p.stderr
    shown = redact(out) if redact else out
    log.write_text(shown)
    res = {"cmd": cmd, "exit": p.returncode, "raw_exit": p.returncode, "log": str(log)}
    if regex and count_tests:
        res["tests_ran"] = count_tests(regex, out)
        if res["tests_ran"] == 0:
            res["exit"] = res["exit"] or 1
            res["why"] = "0 tests ran"
    if _judged_nothing(res, regex, out):
        res["did_not_run"] = first_error_line(shown, res.get("why") or f"exit {p.returncode}")
    return res


def run_check(ad: Adapter, step: str, r: Run, run: Callable[[], dict]) -> dict:
    """What `run` returns, tried once more when its command did not run. A class the adapter names wins over that."""
    for _ in range(2):
        res = run()
        if res.get("did_not_run") and named_failure(ad, step, Path(res["log"]).read_text(), r):
            del res["did_not_run"]
        if not res.get("did_not_run"):
            break
    return res


# Third failure in a row stops. LINT has no cap. ENV_FLAKY's free retry does not count;
# once that retry is spent, ENV_FLAKY uses this same cap. ENV_BLOCKED and UNVERIFIABLE never do.
FAILURE_CLASSES = (
    "BUILD_FAIL", "TEST_FAIL", "RUNTIME_BROKEN", "LINT",
    "ENV_FLAKY", "ENV_BLOCKED", "UNVERIFIABLE",
)
STEP_CLASS = {"build": "BUILD_FAIL", "lint": "LINT", "test": "TEST_FAIL", "server": "RUNTIME_BROKEN"}
METHOD_STEP = {"unit": "test", "e2e": "test", "api": "server"}


def named_failure(ad: Adapter, step: str, output: str, r: Run) -> str:
    """The class the adapter's `failure_class` gives this output, or ''."""
    try:
        got = ad.failure_class(step, output, r)
    except Exception as e:
        print(f"WARN failure_class hook failed: {e}")
        got = None
    return got if got in FAILURE_CLASSES else ""


def classify_failure(ad: Adapter, step: str, output: str, r: Run) -> str:
    """Step default, refined by the adapter's `failure_class`."""
    return named_failure(ad, step, output, r) or STEP_CLASS[step]


# ---------------------------------------------------------------- proof and verify index

def proofs(r: Run) -> list[dict]:
    path = r.dir / "verify" / "proofs.jsonl"
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()] if path.exists() else []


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


# ---------------------------------------------------------------- review

def reviews_path(r: Run) -> Path:
    return r.dir / "reports" / "reviews.json"


def load_reviews(r: Run) -> list[dict]:
    p = reviews_path(r)
    return json.loads(p.read_text()) if p.exists() else []


REVIEW_CHECKS = ".harness/review-checks.md"


def check_names(text: str) -> set[str]:
    return set(re.findall(r"\bRC-\d+\b", text))


def known_checks(main: Path) -> set[str]:
    p = main / REVIEW_CHECKS
    return check_names(p.read_text()) if p.exists() else set()


def pr_view(r: Run) -> dict | None:
    s = r.state()
    if not s.pr:
        return None
    p = gh("pr", "view", s.pr, "--json", "isDraft,body,state,url,headRefOid", cwd=r.root)
    return json.loads(p.stdout) if p.returncode == 0 else None


def _expand_at(cmd: str, r: Run, root: Path) -> str:
    """Like expand(), but `{root}` is this worktree, not the feature one."""
    expanded = expand(cmd, r)
    feature = shlex.quote(str(r.root))
    if feature:
        expanded = expanded.replace(feature, shlex.quote(str(root)))
    return expanded


def changed_files(r: Run) -> list[str]:
    """The files this run changed, measured from the merge base with the remote base.

    From the merge base, so a merge or rebase onto a newer base does not count other
    people's files. With no merge base, from the recorded base sha.
    """
    s = r.state()
    since = git(r.root, "merge-base", "HEAD", f"{r.config['repo']['remote']}/{s.must(State.base)}", check=False)
    diff = git(r.root, "diff", "--name-only", "--no-renames", "-z", since or s.must(State.base_sha), "HEAD")
    return [path for path in diff.split("\0") if path]
