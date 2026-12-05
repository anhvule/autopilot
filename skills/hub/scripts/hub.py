#!/usr/bin/env python3
"""hub: the optional planning repo for multi-repo projects — registry, tasks, safe pulls, clarify answers.

Run from inside the hub repo (the folder with hub.toml). `hub.py <command> --help` lists arguments.
Exit codes: 0 ok · 1 rule failed · 2 usage or environment error.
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
import datetime as dt
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build" / "scripts"))
import bootstrap  # noqa: E402
import harness as h  # noqa: E402

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+){0,3}$")
TICKET_RE = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
URL_RE = re.compile(r"https?://\S+")
CITE_RE = re.compile(r"\b([\w.-]+):([\w./@+-]+?):(\d+)(?:-\d+)?@([0-9a-f]{7,40})\b")
KINDS = ("answer", "investigate", "spec")
STATUSES = ("INVESTIGATE", "REPORTED", "ANSWERED", "CLEANED")
NOTHING = "Nothing needs you"
HUB_GITIGNORE = "tasks/\n.worktrees/\n__pycache__/\n"
HUB_CLAUDE = """# Hub

Planning repo for a multi-repo project. It never builds tickets: `/harness:build` runs in each product repo.

- Every ask starts with `/harness:hub <the ask>`.
- `hub.toml` is the repo registry. Read a repo's row (role, guides, extras) before working in that repo.
- `tasks/<slug>/` holds one task each. Resume a task from its files, never from chat.
- Pull a repo with `hub.py pull` before reading it, and cite `repo:path:line@sha`.
"""


class Hub:
    def __init__(self, start: Path | None = None):
        start = (start or Path.cwd()).resolve()
        for d in (start, *start.parents):
            if (d / "hub.toml").exists():
                self.root = d
                break
        else:
            raise h.Usage("not inside a hub (no hub.toml): run `hub.py init <path>` first")
        with (self.root / "hub.toml").open("rb") as f:
            self.cfg = tomllib.load(f)
        self.cfg.setdefault("repos", {})

    @property
    def tasks(self) -> Path:
        return self.root / "tasks"

    def repo(self, name: str) -> dict:
        if name not in self.cfg["repos"]:
            raise h.Usage(f"no repo '{name}' in hub.toml (have: {', '.join(self.cfg['repos']) or 'none'})")
        return self.cfg["repos"][name]

    def save(self) -> None:
        write_registry(self.root / "hub.toml", self.cfg)

    def task(self, slug: str) -> Path:
        d = self.tasks / slug
        if not (d / "state.yaml").exists():
            raise h.Usage(f"no task {slug}")
        return d


def write_registry(path: Path, cfg: dict) -> None:
    out = ["# hub.toml — the repo registry. One [repos.<name>] table per repo; read its row before working there.", ""]
    for section, values in cfg.items():
        if section == "repos":
            continue
        out.append(f"[{section}]")
        out += [f"{k} = {bootstrap.toml_value(v)}" for k, v in values.items()]
        out.append("")
    for name, row in cfg.get("repos", {}).items():
        out.append(f"[repos.{name}]")
        out += [f"{k} = {bootstrap.toml_value(v)}" for k, v in row.items()]
        out.append("")
    path.write_text("\n".join(out))


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def journal(task: Path, kind: str, text: str) -> None:
    with (task / "journal.md").open("a") as f:
        f.write(f"- {now()} **{kind}** {text}\n")


def merge_json(path: Path, key_path: list[str], values: list[str]) -> list[str]:
    data = json.loads(path.read_text()) if path.exists() else {}
    node = data
    for k in key_path[:-1]:
        node = node.setdefault(k, {})
    lst = node.setdefault(key_path[-1], [])
    added = [v for v in values if v not in lst]
    lst += added
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    return added


# ---------------------------------------------------------------- init and registry

def hub_secret_deny(root: Path) -> int:
    try:
        return bootstrap.install_secret_deny(
            root, root / ".claude" / "settings.json",
            bootstrap.secret_patterns(h.SECRET_GLOBS, []))
    except bootstrap.DenyManifestError as e:
        raise h.Fail(str(e)) from e


def cmd_init(a) -> int:
    root = Path(a.path).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    if (root / "hub.toml").exists():
        added = hub_secret_deny(root)
        print(f"EXISTS {root}")
        print(f"MERGED {added} secret deny rule(s) into .claude/settings.json")
        return 0
    write_registry(root / "hub.toml", {"hub": {"name": root.name}, "repos": {}})
    (root / "CLAUDE.md").write_text(HUB_CLAUDE)
    (root / ".gitignore").write_text(HUB_GITIGNORE)
    (root / "tasks").mkdir(exist_ok=True)
    hub_secret_deny(root)
    merge_json(root / ".claude" / "settings.json", ["permissions", "additionalDirectories"], [])
    if not (root / ".git").exists():
        subprocess.run(["git", "init", "-q", str(root)], check=True)
    print(f"HUB {root}\nNext: `hub.py repo add <name> --path <checkout> --role \"…\"` for each repo.")
    return 0


def cmd_repo(a) -> int:
    hub = Hub()
    if a.action == "list":
        for name, row in hub.cfg["repos"].items():
            print(f"{name:16} {row.get('mode', 'build'):17} {row.get('path')}  — {row.get('role', '')[:70]}")
        return 0
    if not SLUG_RE.match(a.name):
        raise h.Usage("repo names are short kebab-case (they appear in every citation)")
    path = Path(a.path).expanduser().resolve()
    if not (path / ".git").exists():
        raise h.Usage(f"{path} is not a git checkout")
    if not a.role:
        raise h.Usage("--role: what it is, how it deploys, who calls it, its gotchas — one paragraph")
    row = hub.cfg["repos"].get(a.name, {})
    row.update({"path": str(path), "role": a.role, "mode": "investigate-only" if a.investigate_only else "build",
                "base": a.base or row.get("base") or detect_base(path), "branch_prefix": a.branch_prefix or row.get("branch_prefix", ""),
                "guides": a.guides or row.get("guides") or [g for g in bootstrap.GUIDES if (path / g).exists()],
                "pr_notes": a.pr_notes or row.get("pr_notes", ""), "extras": a.extra or row.get("extras", [])})
    hub.cfg["repos"][a.name] = row
    hub.save()
    # The hub reads sibling repos through additionalDirectories, never --add-dir (that imports their skills).
    merge_json(hub.root / ".claude" / "settings.json", ["permissions", "additionalDirectories"], [str(path)])
    print(f"REGISTERED {a.name} ({row['mode']}) → {path}")
    if row["mode"] == "build" and (path / ".harness" / "config.toml").exists():
        cfg = h.load_config(path)
        cfg["hub"]["tasks_dir"] = str(hub.tasks)
        bootstrap.write_toml(path / ".harness" / "config.toml", cfg)
        merge_json(path / ".claude" / "settings.local.json", ["permissions", "additionalDirectories"], [str(hub.tasks)])
        print(f"LINKED {a.name}: its runs read and park questions under {hub.tasks} (`/harness:build <T> --hub <slug>`)")
    elif row["mode"] == "build":
        print(f"NOTE {a.name} has no .harness/: run /harness:harness-init there, then `hub.py repo add` again to link it")
    return 0


def detect_base(path: Path) -> str:
    p = subprocess.run(["git", "-C", str(path), "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
                       capture_output=True, text=True)
    return p.stdout.strip().split("/", 1)[-1] if p.returncode == 0 else "main"


# ---------------------------------------------------------------- tasks

def task_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.lower())}


def cmd_find(a) -> int:
    hub = Hub()
    ask = " ".join(a.ask)
    tickets, links, words = set(TICKET_RE.findall(ask)), set(URL_RE.findall(ask)), task_words(ask)
    scored = []
    for sp in sorted(hub.tasks.glob("*/state.yaml")):
        d, state = sp.parent, h.read_flat(sp)
        if state.get("status") == "CLEANED":
            continue
        inputs = (d / "inputs.md").read_text() if (d / "inputs.md").exists() else ""
        owned = set(TICKET_RE.findall(inputs)) | {p.stem for p in (d / "tickets").glob("*.md")}
        score = 10 * len(tickets & owned) + 8 * len(links & set(URL_RE.findall(inputs)))
        score += 2 * len(set(d.name.split("-")) & words)
        tw = task_words(inputs)
        if tw and words:
            score += round(5 * len(tw & words) / len(tw | words))
        if score:
            scored.append((score, d.name))
    scored.sort(reverse=True)
    if scored and scored[0][0] >= 8 and (len(scored) == 1 or scored[1][0] * 2 <= scored[0][0]):
        print(f"RESUME {scored[0][1]}")
    elif scored and scored[0][0] >= 2:
        print("ASK " + " ".join(name for _, name in scored[:2]))
    else:
        print("NEW")
    return 0


def cmd_new(a) -> int:
    hub = Hub()
    if not SLUG_RE.match(a.slug) or TICKET_RE.search(a.slug.upper()):
        raise h.Usage("slug: kebab-case, at most 4 words, no ticket ids (the tracker turns them into links)")
    words = a.ask or []
    # Trailing words are unrecognized leftovers on some Pythons and `ask` on others.
    if a.ask_file and words:
        raise h.Usage("--ask-file and trailing words are not both allowed; give the ask as one or the other")
    d = hub.tasks / a.slug
    if (d / "state.yaml").exists():
        raise h.Usage(f"task {a.slug} exists: resume it")
    try:
        ask = Path(a.ask_file).read_text() if a.ask_file else " ".join(words)
    except OSError as e:
        raise h.Usage(f"cannot read --ask-file: {e.strerror or e}") from e
    if not ask.strip():
        raise h.Usage("give the ask verbatim: --ask-file <file> or trailing words")
    d.mkdir(parents=True)
    (d / "inputs.md").write_text(f"# {a.slug} inputs (verbatim, append-only)\n\n## {now()}\n{ask.strip()}\n")
    h.write_flat(d / "state.yaml", {"kind": a.kind, "status": "INVESTIGATE", "repos": "", "created": now(),
                                     "reported": ""})
    (d / "INDEX.md").write_text(f"# {a.slug} index\n\n| I need | Read | Status |\n|---|---|---|\n"
                                f"| the ask | inputs.md | current |\n| what we found | findings.md | current |\n"
                                f"| settled forks | DECISIONS.md | current |\n")
    (d / "DECISIONS.md").write_text(f"# {a.slug} decisions (append-only; every row sourced)\n\n"
                                    "| # | Decision | Source | Date |\n|---|---|---|---|\n")
    journal(d, "started", f"{a.kind}: {ask.strip()[:120]}")
    print(f"NEW {a.slug} ({a.kind}) → {d}")
    return 0


def cmd_state(a) -> int:
    d = Hub().task(a.slug)
    s = h.read_flat(d / "state.yaml")
    for kv in a.set or []:
        k, _, v = kv.partition("=")
        if k == "status" and v not in STATUSES:
            raise h.Usage(f"status must be one of {STATUSES}")
        s[k] = v
    if a.set:
        h.write_flat(d / "state.yaml", s)
    print("".join(f"{k}: {v}\n" for k, v in s.items()), end="")
    return 0


def cmd_journal(a) -> int:
    journal(Hub().task(a.slug), a.kind, " ".join(a.text))
    print(f"NOTED {a.kind}")
    return 0


# ---------------------------------------------------------------- safe pull

def cmd_pull(a) -> int:
    """Pull a registered repo fast-forward only. Never stash, reset, rebase or discard; record repo@sha."""
    hub = Hub()
    row = hub.repo(a.repo)
    path, base = Path(row["path"]), row.get("base", "main")
    if subprocess.run(["git", "-C", str(path), "fetch", "--quiet", "origin", base], capture_output=True).returncode:
        raise h.Fail(f"fetch of {a.repo} origin/{base} failed: report it instead of reading a stale checkout")
    branch = h.git(path, "branch", "--show-current")
    dirty = h.git(path, "status", "--porcelain", "--untracked-files=no")
    if a.fetch_only or branch != base or dirty:
        sha = h.git(path, "rev-parse", f"origin/{base}")
        if not a.fetch_only:
            why = f"on branch '{branch}'" if branch != base else "has uncommitted changes"
            print(f"NOT PULLED {a.repo}: the checkout {why}. It stays as it is.")
        print(f"READ AT {a.repo}@{sha[:12]}: use `git -C {path} show {sha[:12]}:<path>` and "
              f"`git -C {path} grep -n <pattern> {sha[:12]}`; the working tree is not that commit.")
    else:
        p = subprocess.run(["git", "-C", str(path), "pull", "--ff-only", "--no-rebase", "--no-autostash",
                            "--quiet", "origin", base], capture_output=True, text=True)
        if p.returncode:
            raise h.Fail(f"pull of {a.repo} is not a fast-forward: stop and report ({p.stderr.strip()[:200]})")
        sha = h.git(path, "rev-parse", "HEAD")
        print(f"PULLED {a.repo}@{sha[:12]} ({base}); read the working tree")
    if a.slug:
        d = hub.task(a.slug)
        s = h.read_flat(d / "state.yaml")
        repos = dict(x.split("@", 1) for x in s.get("repos", "").split(",") if "@" in x)
        repos[a.repo] = sha[:12]
        s["repos"] = ",".join(f"{k}@{v}" for k, v in repos.items())
        h.write_flat(d / "state.yaml", s)
        journal(d, "found", f"read {a.repo}@{sha[:12]}")
    return 0


# ---------------------------------------------------------------- clarify

def clarify_files(hub: Hub, slug: str | None) -> list[Path]:
    pattern = f"{slug}/clarify/*.md" if slug else "*/clarify/*.md"
    return sorted(hub.tasks.glob(pattern))


def cmd_clarify(a) -> int:
    hub = Hub()
    if a.action == "list":
        n = 0
        for f in clarify_files(hub, a.slug):
            for q in h.parse_clarify(f):
                if q.get("status") in (None, "OPEN") or (a.all and q.get("status")):
                    n += 1
                    print(f"{f.parent.parent.name} {f.stem} {q['id']} {q.get('status')} blocking={q.get('blocking')}"
                          f"\n    context: {q.get('context', '')}\n    options: {q.get('options', '')}")
        needs = sum(q.get("status") == "NEEDS-OWNER" for f in clarify_files(hub, a.slug) for q in h.parse_clarify(f))
        print(f"{n} open · {needs} need the owner")
        return 0
    if not (a.slug and a.ticket and a.q):
        raise h.Usage("clarify answer|needs-owner <slug> <ticket> <Qn>")
    path = hub.task(a.slug) / "clarify" / f"{a.ticket.upper()}.md"
    if not path.exists():
        raise h.Usage(f"no clarify file {path}")
    if a.action == "answer":
        if not (a.answer and a.source):
            raise h.Fail("an answer needs --answer and --source (a DECISIONS row, a contract section, an earlier "
                         "answer, or code at a pulled sha). No source → `clarify needs-owner`.")
        if re.search(r"(?i)\b(likely|probably|presumably|seems|i think)\b", a.source):
            raise h.Fail("a 'likely' never settles a product call: cite a settled source or mark NEEDS-OWNER")
        fields = {"status": "ANSWERED", "answer": a.answer, "source": a.source, "answered": now(),
                  "answered_by": a.by, "cause": a.cause or ""}
    else:
        fields = {"status": "NEEDS-OWNER", "answered_by": "", "cause": a.cause or "product"}
    set_block(path, a.q, fields)
    journal(hub.task(a.slug), "decided" if a.action == "answer" else "blocked",
            f"{a.ticket.upper()} {a.q} {fields['status']}" + (f": {a.answer} ({a.source})" if a.action == "answer" else ""))
    print(f"{a.ticket.upper()} {a.q} {fields['status']}")
    return 0


def set_block(path: Path, qid: str, fields: dict) -> None:
    text = path.read_text()
    m = re.search(rf"(?ms)^## {re.escape(qid)}\s*$(.*?)(?=^## Q\d+\s*$|\Z)", text)
    if not m:
        raise h.Usage(f"no {qid} in {path}")
    block = m.group(1)
    for k, v in fields.items():
        if re.search(rf"(?m)^{k}:", block):
            block = re.sub(rf"(?m)^{k}:.*$", lambda _: f"{k}: {v}", block, count=1)
        else:
            block = block.rstrip("\n") + f"\n{k}: {v}\n"
    path.write_text(text[:m.start(1)] + block + text[m.end(1):])


# ---------------------------------------------------------------- decisions

def add_decision(d: Path, text: str, source: str) -> int:
    if not source:
        raise h.Fail("every decision row is sourced: `owner <date>`, a doc section, or repo:path:line@sha")
    path = d / "DECISIONS.md"
    n = 1 + len(re.findall(r"(?m)^\| \d+ \|", path.read_text()))
    with path.open("a") as f:
        f.write(f"| {n} | {text.replace('|', '/')} | {source.replace('|', '/')} | {dt.date.today()} |\n")
    journal(d, "decided", f"DECISIONS #{n}: {text}")
    return n


def cmd_decision(a) -> int:
    print(f"DECISION #{add_decision(Hub().task(a.slug), a.text, a.source)}")
    return 0


# ---------------------------------------------------------------- deliverable checks

def readthis_problems(text: str) -> list[str]:
    problems = []
    if "**Read this**" not in text[:1500]:
        problems.append("the deliverable must open with a **Read this** box")
        return problems
    box = text[text.index("**Read this**"):][:1500]
    if not re.search(r"(?m)^What:", box):
        problems.append("Read-this box needs `What:`")
    m = re.search(r"(?ms)^Needs you:(.*?)(?=^\S[^\n]*:|\n\n|\Z)", box)
    if not m:
        problems.append("Read-this box needs `Needs you:`")
    else:
        body = m.group(1).strip()
        if NOTHING not in body and not re.search(r"(?m)^\s*\d+[.)]", body):
            problems.append(f"Needs you: numbered items, or '{NOTHING} — <findings are final>'")
        if re.search(r"(?i)confirm (my|the|this) recommendation|do you agree", body):
            problems.append("'confirm my recommendation' is never a Needs-you item: decide it and say so")
    return problems


def cmd_check(a) -> int:
    hub = Hub()
    d = hub.task(a.slug)
    s = h.read_flat(d / "state.yaml")
    problems = []
    findings = d / "findings.md"
    if s.get("kind") == "investigate":
        if not findings.exists():
            problems.append("missing findings.md")
        else:
            text = findings.read_text()
            problems += readthis_problems(text)
            pulled = dict(x.split("@", 1) for x in s.get("repos", "").split(",") if "@" in x)
            cites = CITE_RE.findall(text)
            if not cites:
                problems.append("findings cite nothing: every claim cites repo:path:line@sha")
            for repo, _, _, sha in cites:
                if repo not in hub.cfg["repos"]:
                    problems.append(f"cites unknown repo '{repo}'")
                elif repo not in pulled:
                    problems.append(f"cites {repo} but it was never pulled for this task (`hub.py pull {repo} --slug`)")
                elif not pulled[repo].startswith(sha[:7]) and not sha.startswith(pulled[repo][:7]):
                    problems.append(f"cites {repo}@{sha[:12]}, but the task read {repo}@{pulled[repo]}")
    index = (d / "INDEX.md").read_text() if (d / "INDEX.md").exists() else ""
    for row in re.findall(r"(?m)^\|[^|]+\|\s*([\w./-]+\.md)\s*\|\s*(\w+)", index):
        if row[1].lower() == "current" and not (d / row[0]).exists() and row[0] != "findings.md":
            problems.append(f"INDEX routes to {row[0]}, which does not exist")
    if problems:
        print("NOT READY:\n" + "\n".join(f"  - {p}" for p in dict.fromkeys(problems)))
        return 1
    if s.get("status") == "INVESTIGATE":
        s.update(status="REPORTED" if s.get("kind") == "investigate" else "ANSWERED", reported=now())
        h.write_flat(d / "state.yaml", s)
        journal(d, "shipped", f"{s['status'].lower()}")
    print(f"READY {a.slug}")
    return 0


# ---------------------------------------------------------------- CLI

def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="hub.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="create a hub skeleton (hub.toml, CLAUDE.md, tasks/, settings, git)")
    s.add_argument("path")
    s.set_defaults(fn=cmd_init)

    s = sub.add_parser("repo", help="register a repo (and link its harness to the hub), or list the registry")
    s.add_argument("action", choices=["add", "list"])
    s.add_argument("name", nargs="?")
    s.add_argument("--path")
    s.add_argument("--role")
    s.add_argument("--base")
    s.add_argument("--branch-prefix")
    s.add_argument("--guides", nargs="*")
    s.add_argument("--pr-notes")
    s.add_argument("--extra", nargs="*", help="hard quirks, one per argument")
    s.add_argument("--investigate-only", action="store_true", help="the hub only reads it (reference or backend)")
    s.set_defaults(fn=cmd_repo)

    s = sub.add_parser("find", help="match an ask to a task: RESUME <slug> | ASK <a> <b> | NEW")
    s.add_argument("ask", nargs="+")
    s.set_defaults(fn=cmd_find)

    s = sub.add_parser("new", help="create tasks/<slug>/ with the ask verbatim")
    s.add_argument("slug")
    s.add_argument("ask", nargs="*")
    s.add_argument("--kind", choices=KINDS, required=True)
    s.add_argument("--ask-file")
    s.set_defaults(fn=cmd_new)

    s = sub.add_parser("state", help="print or set a task's state.yaml")
    s.add_argument("slug")
    s.add_argument("--set", nargs="+", metavar="KEY=VALUE")
    s.set_defaults(fn=cmd_state)

    s = sub.add_parser("journal", help="append a dated journal entry")
    s.add_argument("slug")
    s.add_argument("kind", choices=["found", "decided", "blocked", "fixed", "shipped"])
    s.add_argument("text", nargs="+")
    s.set_defaults(fn=cmd_journal)

    s = sub.add_parser("pull", help="pull a registered repo fast-forward only and record repo@sha")
    s.add_argument("repo")
    s.add_argument("--slug", help="task to record the sha in")
    s.add_argument("--fetch-only", action="store_true", help="never touch the checkout; read at origin/<base>")
    s.set_defaults(fn=cmd_pull)

    s = sub.add_parser("clarify", help="list parked build questions, answer one from a source, or mark NEEDS-OWNER")
    s.add_argument("action", choices=["list", "answer", "needs-owner"])
    s.add_argument("slug", nargs="?")
    s.add_argument("ticket", nargs="?")
    s.add_argument("q", nargs="?")
    s.add_argument("--answer")
    s.add_argument("--source")
    s.add_argument("--by", choices=["hub", "owner"], default="hub")
    s.add_argument("--cause", choices=["spec-said", "backend", "product", "design", "tooling", "code"])
    s.add_argument("--all", action="store_true", help="list answered questions too")
    s.set_defaults(fn=cmd_clarify)

    s = sub.add_parser("decision", help="append a sourced row to a task's DECISIONS.md")
    s.add_argument("slug")
    s.add_argument("text")
    s.add_argument("--source", required=False)
    s.set_defaults(fn=cmd_decision)

    s = sub.add_parser("check", help="a task's deliverable is ready: Read-this box, citations at pulled shas")
    s.add_argument("slug")
    s.set_defaults(fn=cmd_check)

    import spec
    spec.register(sub, sys.modules[__name__])
    return p


def main(argv=None) -> int:
    # argparse stops `ask` (nargs='*') at the first option, so
    # `new <slug> --kind <kind> <ask…>` leaves the ask unrecognized.
    # Later Pythons put those words in `ask` instead; `cmd_new` refuses either form.
    a, extra = parser().parse_known_args(argv)
    if extra:
        if a.cmd == "new" and not any(x.startswith("-") for x in extra):
            a.ask = [*(a.ask or []), *extra]
        else:
            parser().error("unrecognized arguments: " + " ".join(extra))
    try:
        return a.fn(a)
    except h.Fail as e:
        print(f"FAIL {e}")
        return 1
    except h.Usage as e:
        print(f"ERROR {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
