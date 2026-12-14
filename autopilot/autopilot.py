#!/usr/bin/env python3
"""The Autopilot: picks up tickets the owner made ready, starts one run each, watches it, cleans up.

  autopilot.py run [--once] [--dry-run] | status | check | reset <T> | adopt <T> | ticket <T> --contract <file>

Machine config and state live in ~/.harness/autopilot/ (override with $HARNESS_HOME):
config.toml · ledger.json · events.log · autopilot.lock · PAUSE. It never decides product questions, never
writes into a run folder, and writes to Linear once per ticket: the move to "started".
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
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "build" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import trigger  # noqa: E402

HARNESS = PLUGIN / "skills" / "build" / "scripts" / "harness.py"
LIVE = {"claimed", "dispatched", "running", "blocked", "cleaning"}
GRACE_SECONDS = 600


def home() -> Path:
    return Path(os.environ.get("HARNESS_HOME") or Path.home() / ".harness") / "autopilot"


# ---------------------------------------------------------------- config and ledger

DEFAULTS = {"interval": 300, "global_cap": 3, "owner": "", "repos": {},
            "ai": {"claude": {"cmd": "claude"}}}


def load_config(path: Path | None = None) -> dict:
    path = path or home() / "config.toml"
    cfg = {**DEFAULTS, **(tomllib.loads(path.read_text()) if path.exists() else {})}
    for name, repo in cfg["repos"].items():
        repo.setdefault("cap", 1)
        repo.setdefault("ai", "claude")
        if not repo.get("path"):
            raise SystemExit(f"config: [repos.{name}] needs a path")
    return cfg


class Ledger:
    """Every ticket the Autopilot knows, claimed before any terminal opens."""

    def __init__(self, path: Path):
        self.path = path
        self.data = json.loads(path.read_text()) if path.exists() else {}
        self.data.setdefault("tickets", {})
        self.data.setdefault("refusals", {})

    @property
    def tickets(self) -> dict:
        return self.data["tickets"]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True))
        os.replace(tmp, self.path)

    def live(self, repo: str | None = None) -> int:
        return sum(1 for t in self.tickets.values()
                   if (t["status"] in LIVE or (t["status"] == "adopted" and t.get("active")))
                   and (repo is None or t["repo"] == repo))


# ---------------------------------------------------------------- real dependencies

def description_history(created_at: str, creator: str, nodes: list[dict]) -> list[dict]:
    """Description authors, oldest first. Creating the ticket is the first write of the description,
    so a ticket made with its notes block and never edited was last edited by its creator."""
    edits = [{"at": h["createdAt"], "editor": (h["descriptionUpdatedBy"] or {}).get("id", "")}
             for h in nodes if h.get("updatedDescription")]
    return [{"at": created_at, "editor": creator}, *edits]


def _unwrap_wrapped(text: str) -> str:
    """Drop one fence or backtick pair that wraps the whole string.

    A fence is removed only when its first closing line is the end of the text, so a
    description that starts with one sample and ends with another is left intact. The
    opening fence may be longer than three backticks, which is how a fence wraps a sample.
    """
    text = (text or "").strip()
    ticks = re.fullmatch(r"`([^`]+)`", text)
    if ticks:
        return ticks.group(1).strip()
    lines = text.split("\n")
    opener = re.fullmatch(r"(`{3,})[^`]*", lines[0]) if lines else None
    if not opener:
        return text
    closer = re.compile(rf"`{{{len(opener.group(1))},}}[ \t]*")
    for index in range(1, len(lines)):
        if closer.fullmatch(lines[index]):
            if any(line.strip() for line in lines[index + 1:]):
                return text
            return "\n".join(lines[1:index]).strip()
    return text


def contract_text(ticket: dict) -> str:
    """The ticket as a contract file.

    A code fence or backticks wrapping the whole title or description is removed. The description,
    minus the Owner's notes block, is kept when it already has headings, and becomes ``## Goal``
    only when it has none.
    """
    title = _unwrap_wrapped(ticket.get("title", ""))
    body = _unwrap_wrapped(ticket.get("description", ""))
    starts = [m.start() for m in re.finditer(r"(?im)^\W*owner'?s notes\W*$", body)]
    body = (body[:starts[-1]] if starts else body).strip()
    head = f"# {ticket['id']} \u2014 {title}\n\n"
    if body and re.search(r"(?m)^#{1,6} \S", body):
        return head + body + "\n"
    return head + "## Goal\n" + (body or title) + "\n"


class Linear:
    """Minimal GraphQL client. NOT yet exercised against live Linear: check it on a scratch ticket first."""
    URL = "https://api.linear.app/graphql"

    def __init__(self):
        self.key = os.environ.get("LINEAR_API_KEY") or subprocess.run(
            ["security", "find-generic-password", "-s", "harness-linear", "-w"],
            capture_output=True, text=True).stdout.strip()

    def q(self, query: str, variables: dict | None = None) -> dict:
        req = urllib.request.Request(self.URL, json.dumps({"query": query, "variables": variables or {}}).encode(),
                                     {"Authorization": self.key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = json.load(r)
        if body.get("errors"):
            raise RuntimeError(body["errors"][0]["message"])
        return body["data"]

    def candidates(self, owner: str) -> list[dict]:
        data = self.q("""query($o:ID!){ issues(filter:{assignee:{id:{eq:$o}},state:{type:{in:["unstarted","started","backlog"]}}}){
          nodes{ identifier title description createdAt creator{id} state{type} assignee{id} team{key}
                 history(first:50){nodes{createdAt updatedDescription descriptionUpdatedBy{id}}}
                 inverseRelations{nodes{type issue{identifier state{type}}}} } } }""", {"o": owner})
        out = []
        for n in data["issues"]["nodes"]:
            hist = description_history(n["createdAt"], (n["creator"] or {}).get("id", ""), n["history"]["nodes"])
            out.append({"id": n["identifier"], "title": n["title"], "description": n["description"] or "",
                        "assignee": (n["assignee"] or {}).get("id"), "state_type": n["state"]["type"],
                        "team": n["team"]["key"], "description_history": hist,
                        "blocked_by": [{"id": r["issue"]["identifier"], "state_type": r["issue"]["state"]["type"]}
                                       for r in n["inverseRelations"]["nodes"] if r["type"] == "blocks"]})
        return out

    def issue(self, identifier: str) -> dict | None:
        node = self.q("query($i:String!){issue(id:$i){identifier title description}}", {"i": identifier})["issue"]
        if not node:
            return None
        return {"id": node.get("identifier") or identifier, "title": node.get("title") or "",
                "description": node.get("description") or ""}

    def mark_started(self, ticket: str) -> None:
        d = self.q("query($i:String!){issue(id:$i){id team{states{nodes{id type}}}}}", {"i": ticket})["issue"]
        state = next(s["id"] for s in d["team"]["states"]["nodes"] if s["type"] == "started")
        self.q("mutation($i:String!,$s:String!){issueUpdate(id:$i,input:{stateId:$s}){success}}",
               {"i": d["id"], "s": state})


class Real:
    def __init__(self, cfg: dict):
        from terminal import Tmux
        self.cfg, self.terminal, self.linear = cfg, Tmux(), Linear()

    def candidates(self) -> list[dict]:
        return self.linear.candidates(self.cfg["owner"])

    def harness_state(self, repo_path: str, ticket: str) -> dict | None:
        p = subprocess.run([sys.executable, str(HARNESS), "state", ticket, "--json"], cwd=repo_path,
                           capture_output=True, text=True)
        return json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else None

    def existing(self, repo_path: str, ticket: str) -> str | None:
        if (Path(repo_path) / "task" / ticket / "state.yaml").exists():
            return "run folder"
        if self.terminal.status(ticket) != "missing":
            return "terminal window"
        p = subprocess.run(["gh", "pr", "list", "--state", "open", "--search", ticket, "--json", "number"],
                           cwd=repo_path, capture_output=True, text=True)
        return "open PR" if p.returncode == 0 and json.loads(p.stdout or "[]") else None

    def pr_state(self, repo_path: str, pr: str) -> str:
        p = subprocess.run(["gh", "pr", "view", pr, "--json", "state", "-q", ".state"], cwd=repo_path,
                           capture_output=True, text=True)
        return p.stdout.strip() or "UNKNOWN"

    def pr_health(self, repo_path: str, pr: str) -> dict:
        """CI and mergeability for a delivered PR. Used by PR watch."""
        p = subprocess.run(
            ["gh", "pr", "view", pr, "--json", "state,statusCheckRollup,mergeable"],
            cwd=repo_path, capture_output=True, text=True)
        if p.returncode != 0 or not p.stdout.strip():
            return {"state": "UNKNOWN", "ci": "unknown", "failing": [], "mergeable": None}
        data = json.loads(p.stdout)
        return summarize_pr_health(data)

    def cleaned(self, repo_path: str, ticket: str) -> bool:
        # cleanup moves the whole run folder into the archive, so the folder going away is the signal.
        # (An archive entry can predate this run: a reset and re-run would look cleaned at once.)
        return not (Path(repo_path) / "task" / ticket).exists()

    def notify(self, message: str) -> None:
        subprocess.run(["osascript", "-e", f'display notification {json.dumps(message)} with title "Autopilot"'],
                       capture_output=True)

    def now(self) -> float:
        return time.time()


def summarize_pr_health(data: dict) -> dict:
    """Turn `gh pr view --json state,statusCheckRollup,mergeable` into a small health dict."""
    rollup = data.get("statusCheckRollup") or []
    failing = []
    pending = False
    for check in rollup:
        name = check.get("name") or check.get("context") or "check"
        conclusion = (check.get("conclusion") or "").upper()
        status = (check.get("status") or "").upper()
        state = (check.get("state") or "").upper()  # status contexts
        if conclusion in ("FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED") or state in ("FAILURE", "ERROR"):
            failing.append(name)
        elif status in ("QUEUED", "IN_PROGRESS", "PENDING") or state in ("PENDING", "EXPECTED") or (
                not conclusion and not state and status not in ("COMPLETED",)):
            if status or state or check.get("conclusion") is None:
                pending = pending or status in ("QUEUED", "IN_PROGRESS", "PENDING") or state in ("PENDING", "EXPECTED")
    if failing:
        ci = "red"
    elif pending:
        ci = "pending"
    elif rollup:
        ci = "green"
    else:
        ci = "pending"  # no checks yet is not green
    mergeable = data.get("mergeable")
    clean = None if mergeable in (None, "UNKNOWN") else mergeable == "MERGEABLE"
    return {
        "state": data.get("state") or "UNKNOWN",
        "ci": ci,
        "failing": failing,
        "mergeable": clean,
        "mergeable_raw": mergeable,
    }


# ---------------------------------------------------------------- the pass

class Pass:
    def __init__(self, cfg: dict, ledger: Ledger, deps, dry_run: bool = False):
        self.cfg, self.ledger, self.d, self.dry = cfg, ledger, deps, dry_run
        self.log = home() / "events.log"

    def event(self, text: str, notify: bool = False) -> None:
        print(text)
        if self.dry:
            return
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with self.log.open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {text}\n")
        if notify:
            self.d.notify(text)

    def refuse(self, ticket: str, reason: str) -> None:
        print(f"not picked up {ticket} [{reason}]")
        seen = self.ledger.data["refusals"].setdefault(ticket, [])
        if reason not in seen:
            seen.append(reason)
            self.event(f"not picked up {ticket} [{reason}]", notify=True)

    def route(self, ticket: dict, notes: dict) -> str | None:
        repos = self.cfg["repos"]
        if notes.get("repo") in repos:
            return notes["repo"]
        for name, r in repos.items():
            if ticket.get("team") and ticket["team"] == r.get("team"):
                return name
        for name, r in repos.items():
            if r.get("prefix") and ticket["id"].startswith(r["prefix"] + "-"):
                return name
        return None

    def pick_up(self) -> None:
        for t in self.d.candidates():
            tid = t["id"].upper()
            if tid in self.ledger.tickets:
                continue
            preview = trigger.parse_notes(t.get("description", ""))
            routed = self.route(t, preview)
            ok, reason, notes = trigger.check(t, self.cfg["owner"], files=False)
            if not ok:
                if reason not in ("not-assigned-to-owner", "ticket-closed", "no-ready-marker"):
                    self.refuse(tid, reason)
                continue
            if not routed:
                self.refuse(tid, "no-repo")
                continue
            repo = routed
            ok, reason, notes = trigger.check(t, self.cfg["owner"], Path(self.cfg["repos"][repo]["path"]))
            if not ok:
                if reason not in ("not-assigned-to-owner", "ticket-closed", "no-ready-marker"):
                    self.refuse(tid, reason)
                continue
            rcfg = self.cfg["repos"][repo]
            existing = self.d.existing(rcfg["path"], tid)
            if existing:
                s = self.d.harness_state(rcfg["path"], tid)
                self.ledger.tickets[tid] = {"status": "adopted", "repo": repo, "adopted_from": existing,
                                            "active": bool(s and not s["done"])}
                self.save()
                self.event(f"adopted {tid} ({existing} already exists)")
                continue
            open_blockers = [b["id"] for b in t.get("blocked_by", []) if b["state_type"] != "completed"]
            if open_blockers:
                self.refuse(tid, f"blocked-by-{open_blockers[0]}")
                continue
            if self.ledger.live(repo) >= rcfg["cap"]:
                self.refuse(tid, f"repo-cap-{repo}")
                continue
            if self.ledger.live() >= self.cfg["global_cap"]:
                self.refuse(tid, "global-cap")
                continue
            self.ledger.data["refusals"].pop(tid, None)
            if self.dry:
                print(f"would pick up {tid} → {repo}")
                continue
            contract = home() / "contracts" / f"{tid}.md"
            contract.parent.mkdir(parents=True, exist_ok=True)
            contract.write_text(contract_text(t))
            self.ledger.tickets[tid] = {"status": "claimed", "repo": repo, "ai": rcfg["ai"],
                                        "title": t.get("title", ""), "claimed_at": self.d.now(),
                                        "hub": notes.get("mc", ""), "contract": str(contract)}
            self.save()
            self.dispatch(tid)

    def save(self) -> None:
        if not self.dry:
            self.ledger.save()

    def dispatch(self, tid: str) -> None:
        rec = self.ledger.tickets[tid]
        path = self.cfg["repos"][rec["repo"]]["path"]
        words = " ".join(rec["title"].split()[:4])
        try:
            agent = self.cfg["ai"][rec["ai"]]["cmd"]
            self.d.terminal.start(tid, words, path, agent)
            cwd = self.d.terminal.cwd(tid)
            if not cwd or Path(cwd).resolve() != Path(path).resolve():
                raise RuntimeError(f"window cwd is {cwd}, expected {path}")
            if not self.d.terminal.wait_ready(tid):
                raise RuntimeError("agent never showed its prompt: look at its window (a trust or warning dialog?)")
            hub = f" --hub {rec['hub']}" if rec.get("hub") else ""
            self.d.terminal.send(tid, f"/harness:build {tid} --unattended --contract {rec['contract']}{hub}")
        except Exception as e:  # noqa: BLE001
            rec["status"] = "failed"
            self.save()
            self.event(f"{tid} failed at dispatch: {e}", notify=True)
            return
        rec["status"] = "dispatched"
        self.save()
        self.event(f"dispatched {tid} → {rec['repo']}")
        try:  # the agent is already running: a Linear failure must not make it untracked
            self.d.linear.mark_started(tid)
        except Exception as e:  # noqa: BLE001
            self.event(f"{tid} is running but the Linear move to started failed: {e}", notify=True)

    def watch(self) -> None:
        for tid, rec in list(self.ledger.tickets.items()):
            if rec["status"] in ("dispatched", "running", "blocked", "delivered", "cleaning"):
                self.watch_one(tid, rec)
            elif rec["status"] == "adopted" and rec.get("repo") in self.cfg["repos"]:
                self.watch_adopted(tid, rec)

    def watch_adopted(self, tid: str, rec: dict) -> None:
        """An adopted run is never dispatched or driven, but while it is live it uses up a cap slot."""
        s = self.d.harness_state(self.cfg["repos"][rec["repo"]]["path"], tid)
        active = bool(s and not s["done"])
        if rec.get("active") != active:
            rec["active"] = active
            self.save()
        # Only an owner can start an investigate run, so one that ends without a PR is always an adopted one.
        # No state means the run folder was archived: keep what was last seen.
        if s and rec.get("verdict") != s.get("verdict"):
            rec["verdict"] = s.get("verdict")
            self.save()
            if rec["verdict"]:
                self.event(f"{tid} delivered · Verdict {rec['verdict']}", notify=True)

    def watch_one(self, tid: str, rec: dict) -> None:
        path = self.cfg["repos"][rec["repo"]]["path"]
        term = self.d.terminal.status(tid)
        if rec["status"] == "cleaning":
            return self.watch_cleanup(tid, rec, path, term)
        s = self.d.harness_state(path, tid)
        if s is None:
            if term in ("missing", "dead"):
                return self.set_status(tid, rec, "lost", f"{tid} lost: agent gone before a run folder existed")
            if self.d.now() - rec["claimed_at"] > GRACE_SECONDS and not rec.get("no_state_notified"):
                rec["no_state_notified"] = True
                self.save()
                self.event(f"{tid}: no run state {GRACE_SECONDS // 60} min after dispatch", notify=True)
            return
        if s["done"]:
            return self.watch_delivered(tid, rec, path, s, term)
        if term in ("missing", "dead") and not s["pr"]:
            return self.set_status(tid, rec, "lost", f"{tid} lost: agent gone before a PR")
        if s["waiting"]:
            if rec["status"] != "blocked":
                self.set_status(tid, rec, "blocked", f"{tid} needs you: {s['waiting_reason']}", notify=True)
        elif rec["status"] != "running":
            self.set_status(tid, rec, "running", f"{tid} running")

    def watch_delivered(self, tid: str, rec: dict, path: str, s: dict, term: str) -> None:
        """PR watch: red CI or conflicts block and notify once; green returns to delivered; then merge cleanup."""
        if not s.get("pr"):
            return
        if self.d.pr_state(path, s["pr"]) == "MERGED":
            rec.pop("watch_problem", None)
            if rec["status"] != "delivered":
                self.set_status(tid, rec, "delivered", f"{tid} delivered {s['pr']}", notify=True)
            return self.try_cleanup(tid, rec, path, s, term)
        health = self.d.pr_health(path, s["pr"]) if hasattr(self.d, "pr_health") else {
            "ci": "green", "failing": [], "mergeable": True}
        problem = None
        if health.get("ci") == "red":
            names = ", ".join(health.get("failing") or ["check"])
            problem = f"CI red: {names}"
        elif health.get("mergeable") is False:
            base = self.cfg["repos"][rec["repo"]].get("base", "main")
            problem = f"conflicts with {base}"
        prev = rec.get("watch_problem")
        if problem:
            if prev != problem or rec["status"] != "blocked":
                rec["watch_problem"] = problem
                self.set_status(tid, rec, "blocked", f"{tid} {problem}", notify=True)
            return
        if prev:
            rec.pop("watch_problem", None)
            self.set_status(tid, rec, "delivered", f"{tid} delivered {s['pr']} (CI green again)", notify=True)
            return
        if rec["status"] != "delivered":
            self.set_status(tid, rec, "delivered", f"{tid} delivered {s['pr']}", notify=True)
        return self.try_cleanup(tid, rec, path, s, term)

    def try_cleanup(self, tid: str, rec: dict, path: str, s: dict, term: str) -> None:
        if not s["pr"] or self.d.pr_state(path, s["pr"]) != "MERGED" or term != "idle":
            return
        if self.dry:
            return print(f"would clean up {tid}")
        self.d.terminal.send(tid, f"/harness:build-cleanup {tid}")
        self.set_status(tid, rec, "cleaning", f"{tid} merged: cleaning up")

    def watch_cleanup(self, tid: str, rec: dict, path: str, term: str) -> None:
        if self.d.cleaned(path, tid):
            self.d.terminal.close(tid)
            return self.set_status(tid, rec, "cleaned", f"{tid} cleaned")
        if term in ("idle", "dead", "missing"):  # the command returned or the agent is gone, nothing archived
            self.set_status(tid, rec, "blocked", f"{tid} cleanup did not finish: look at its window", notify=True)

    def set_status(self, tid: str, rec: dict, status: str, text: str, notify: bool = False) -> None:
        rec["status"], rec["detail"] = status, text
        self.save()
        self.event(text, notify=notify or status in ("lost", "failed"))

    def run(self) -> None:
        self.watch()
        if not (home() / "PAUSE").exists():
            self.pick_up()
        self.save()


# ---------------------------------------------------------------- CLI

def board(ledger: Ledger) -> str:
    rows = [(t, r["repo"], r.get("ai", "-"),
             f"delivered ({r['verdict']})" if r.get("verdict") else r["status"]) for t, r in sorted(ledger.tickets.items())]
    w = [max(len(str(r[i])) for r in rows + [("ticket", "repo", "ai", "status")]) for i in range(4)]
    fmt = "  ".join(f"{{:<{x}}}" for x in w)
    return "\n".join([fmt.format("ticket", "repo", "ai", "status"), *(fmt.format(*r) for r in rows)])


def cmd_ticket(ticket: str, dest: str, linear=None) -> int:
    """Read one Linear issue and write its contract. The harness stays tracker-free."""
    ident = ticket.strip().upper()
    try:
        linear = linear or Linear()
        issue = linear.issue(ident)
    except (RuntimeError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    if not issue:
        print(f"no Linear issue {ident}", file=sys.stderr)
        return 1
    path = Path(dest).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contract_text(issue))
    print(path)
    return 0


def main(argv: list[str] | None = None, deps=None) -> int:
    p = argparse.ArgumentParser(prog="autopilot.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("run")
    s.add_argument("--once", action="store_true")
    s.add_argument("--dry-run", action="store_true")
    sub.add_parser("status")
    sub.add_parser("check")
    for name in ("reset", "adopt"):
        sub.add_parser(name).add_argument("ticket")
    s = sub.add_parser("ticket", help="read one Linear issue and write a contract file")
    s.add_argument("ticket")
    s.add_argument("--contract", required=True, help="file to write")
    a = p.parse_args(argv)
    if a.cmd == "ticket":
        return cmd_ticket(a.ticket, a.contract, deps.linear if deps is not None else None)
    cfg = load_config()
    ledger_path = home() / "ledger.json"

    if a.cmd == "status":
        print(board(Ledger(ledger_path)))
        return 0
    if a.cmd == "check":
        problems = [f"[repos.{n}] path {r['path']} is not a git checkout" for n, r in cfg["repos"].items()
                    if not (Path(r["path"]) / ".git").exists()]
        problems += [] if cfg["owner"] else ["config: owner (Linear user id) is empty"]
        problems += [] if cfg["repos"] else ["config: no [repos.*] defined"]
        print("\n".join(problems) or "OK")
        return 1 if problems else 0
    if a.cmd in ("reset", "adopt"):
        home().mkdir(parents=True, exist_ok=True)
        lock = (home() / "autopilot.lock").open("w")  # a running pass would save its own copy over ours
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("another autopilot is running: stop it (or wait for --once to finish) before changing the ledger",
                  file=sys.stderr)
            return 1
        ledger = Ledger(ledger_path)
        t = a.ticket.upper()
        if a.cmd == "reset":
            ledger.tickets.pop(t, None)
            ledger.data["refusals"].pop(t, None)
        else:
            ledger.tickets[t] = {"status": "adopted", "repo": "-", "adopted_from": "by hand"}
        ledger.save()
        print(f"{a.cmd} {t}")
        return 0

    home().mkdir(parents=True, exist_ok=True)
    lock = (home() / "autopilot.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another autopilot is running", file=sys.stderr)
        return 1
    deps = deps or Real(cfg)
    while True:
        ledger = Ledger(ledger_path)
        Pass(cfg, ledger, deps, a.dry_run).run()
        if a.once or a.dry_run:
            return 0
        time.sleep(cfg["interval"])


if __name__ == "__main__":
    sys.exit(main())
