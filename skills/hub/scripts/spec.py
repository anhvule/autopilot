"""Spec pipeline commands for hub.py: stage, question, coldread, spec-check, probe, figma-shards, ticket, kickoffs.

Registered by `register(sub, m)`, where `m` is the hub module. Goal of the pipeline: ticket contracts a
build run can finish without asking anyone. `spec-check` is the gate.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

STAGES = ("SCOPE", "INVESTIGATE", "ASK", "TICKETS", "COLDREAD", "READY")
REQUIRED = ("brief.md", "findings/synthesis.md", "PRD.md", "INDEX.md", "DECISIONS.md", "tickets/README.md")
SECTIONS = ("goal", "acceptance", "backend reality", "verify", "decisions applied", "out of scope", "open")
METHODS = {"static", "unit", "e2e", "api", "sim", "mock", "tx", "device"}
VALUE_WORDS = r"(?i)\b(buy|sell|send|pay|sign|withdraw|transfer|deposit|swap|purchase|checkout)\b"
SECURITY_WORDS = r"(?i)\b(payment|money|wallet|transfer|withdraw|deposit|card|bank|kyc|identity|auth|login|password|token|api key|secret|signing|personal data|pii|email address|phone number)\b"
SIM_MODEL = r"\b(iPhone|iPad)\s+(\d{1,2}|SE|Pro|Air|mini)\b"
SECRET_KEYS = re.compile(r'(?i)("?(?:[\w-]*(?:token|secret|password|passwd|api_?key|authorization|cookie|session)[\w-]*)"?\s*:\s*)"[^"]*"')


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def header(text: str) -> dict:
    head = text.split("\n## ", 1)[0]
    out = {}
    for key in ("Repo", "Size", "Depends on", "Flag", "Merge"):
        m = re.search(rf"{key}:\s*([^·\n]+)", head)
        out[key.lower()] = m.group(1).strip() if m else ""
    return out


def table_rows(section: str) -> list[list[str]]:
    rows = []
    for line in section.splitlines():
        if line.strip().startswith("|") and not re.match(r"^\|\s*:?-{2,}", line.strip()):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows[1:] if rows else []  # drop the header row


# ---------------------------------------------------------------- stage

def cmd_stage(a, m) -> int:
    hub = m.Hub()
    d = hub.task(a.slug)
    s = m.h.read_flat(d / "state.yaml")
    if a.stage:
        if a.stage not in STAGES:
            raise m.h.Usage(f"stage is one of {STAGES}")
        s["stage"] = a.stage
        m.h.write_flat(d / "state.yaml", s)
        m.journal(d, "decided", f"stage {a.stage}")
    print(f"STAGE {s.get('stage', '-')}")
    return 0


# ---------------------------------------------------------------- product questions (one batch)

def parse_questions(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for chunk in re.split(r"(?m)^## (P\d+)\b", path.read_text())[1:]:
        if re.fullmatch(r"P\d+", chunk):
            out.append({"id": chunk})
            continue
        lines = chunk.splitlines()
        out[-1]["title"] = lines[0].strip(" —-") if lines else ""
        for line in lines[1:]:
            mm = re.match(r"^(\w+):\s*(.*)$", line)
            if mm and mm.group(1) not in out[-1]:
                out[-1][mm.group(1)] = mm.group(2).strip()
    return out


def cmd_question(a, m) -> int:
    hub = m.Hub()
    d = hub.task(a.slug)
    path = d / "questions.md"
    qs = parse_questions(path)
    if a.action == "add":
        if not (a.title and a.context and a.options and a.recommend):
            raise m.h.Usage("question add needs --title --context --options --recommend (self-contained)")
        qid = f"P{len(qs) + 1}"
        with path.open("a") as f:
            f.write(f"\n## {qid} {a.title}\nstatus: OPEN\ncontext: {a.context}\noptions: {a.options}\n"
                    f"recommend: {a.recommend}\nanswer:\nsource:\n")
        print(f"ADDED {qid}")
        return 0
    if a.action == "list":
        open_qs = [q for q in qs if q.get("status") == "OPEN"]
        for i, q in enumerate(open_qs, 1):
            print(f"{i}. **{q['title']}** ({q['id']}) — {q.get('context')}\n   Options: {q.get('options')}\n"
                  f"   Recommended: {q.get('recommend')}\n")
        print(f"{len(open_qs)} open of {len(qs)}")
        return 0
    if not a.qid:
        raise m.h.Usage(f"question {a.action} needs the question id (P<n>)")
    if a.action == "answer":
        if not (a.answer and a.source):
            raise m.h.Fail("an answer needs --answer and --source (`owner <date>` for the owner's answers)")
        fields = {"status": "ANSWERED", "answer": a.answer, "source": a.source}
    else:  # default: unattended runs record the recommended default as an assumption
        q = next((q for q in qs if q["id"] == a.qid), None)
        if not q:
            raise m.h.Usage(f"no {a.qid}")
        fields = {"status": "DEFAULTED", "answer": q.get("recommend", ""), "source": "assumed (unattended), see brief.md"}
        with (d / "brief.md").open("a") as f:
            f.write(f"\n- Assumed {a.qid} {q.get('title')}: {q.get('recommend')} (owner to confirm)\n")
    set_question(path, a.qid, fields)
    if fields["status"] == "ANSWERED":
        q = next(q for q in parse_questions(path) if q["id"] == a.qid)
        m.add_decision(d, f"{q['title']}: {a.answer}", a.source)
    print(f"{a.qid} {fields['status']}")
    return 0


def set_question(path: Path, qid: str, fields: dict) -> None:
    text = path.read_text()
    mm = re.search(rf"(?ms)^## {re.escape(qid)}\b[^\n]*\n(.*?)(?=^## P\d+\b|\Z)", text)
    if not mm:
        raise FileNotFoundError(qid)
    block = mm.group(1)
    for k, v in fields.items():
        block = re.sub(rf"(?m)^{k}:.*$", lambda _: f"{k}: {v}", block, count=1) if re.search(rf"(?m)^{k}:", block) \
            else block.rstrip("\n") + f"\n{k}: {v}\n"
    path.write_text(text[:mm.start(1)] + block + text[mm.end(1):])


# ---------------------------------------------------------------- cold read

def cmd_coldread(a, m) -> int:
    d = m.Hub().task(a.slug)
    contract = d / "tickets" / f"{a.ticket}.md"
    if not contract.exists():
        raise m.h.Usage(f"no {contract}")
    report = Path(a.file)
    qs = len(re.findall(r"(?m)^\s*(?:\d+[.)]|-)\s+.*\?\s*$", report.read_text())) if report.exists() else -1
    if report.exists() and re.search(r"(?i)^\s*0 questions\s*$", report.read_text(), re.M):
        qs = 0
    if qs < 0:
        raise m.h.Usage(f"no cold-read report at {report}")
    out = d / "coldread" / f"{a.ticket}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"contract_sha": sha(contract), "questions": qs, "report": str(report),
                               "at": dt.datetime.now().isoformat(timespec="seconds")}))
    m.journal(d, "found", f"cold read {a.ticket}: {qs} question(s)")
    print(f"COLDREAD {a.ticket} {qs} question(s)" + ("" if qs == 0 else ": fix the contract and read again"))
    return 0 if qs == 0 else 1


# ---------------------------------------------------------------- spec-check

def ticket_ids(d: Path) -> list[str]:
    return sorted(p.stem for p in (d / "tickets").glob("*.md") if p.name != "README.md")


def parse_waves(d: Path) -> dict[str, int]:
    waves, n = {}, 0
    path = d / "tickets" / "README.md"
    for line in path.read_text().splitlines() if path.exists() else []:
        mm = re.match(r"^##\s+W(\d+)\b", line)
        if mm:
            n = int(mm.group(1))
        for t in re.findall(r"^\s*[-*]\s+`?([A-Za-z][\w]*-\d+|[A-Za-z][\w-]*)`?", line) if n else []:
            waves[t] = n
    return waves


def contract_problems(t: str, text: str, ctx: dict) -> list[str]:
    m = ctx["m"]
    sec = m.h.sections(text)
    hd, out = header(text), []
    p = lambda msg: out.append(f"{t}: {msg}")  # noqa: E731
    if hd["repo"] not in ctx["build_repos"]:
        p(f"Repo '{hd['repo']}' is not a registered build repo ({', '.join(ctx['build_repos']) or 'none'})")
    for name in SECTIONS:
        if name not in sec:
            p(f"missing `## {name.title()}`")
    acceptance = [x.group(2).strip() for x in
                  (re.match(r"^\s*(\d+)[.)]\s+(.*)", l) for l in sec.get("acceptance", "").splitlines()) if x]
    if not acceptance:
        p("`## Acceptance` has no numbered items")
    verify = table_rows(sec.get("verify", ""))
    if len(verify) != len(acceptance):
        p(f"{len(acceptance)} acceptance items but {len(verify)} Verify rows (one row per item)")
    for i, row in enumerate(verify):
        method = (row[1] if len(row) > 1 else "").split()[0].split(":")[0].lower() if len(row) > 1 and row[1] else ""
        if method not in METHODS:
            p(f"Verify row {i + 1}: method '{row[1] if len(row) > 1 else ''}' is not one of {sorted(METHODS)}")
        if method == "sim" and i < len(acceptance) and re.search(VALUE_WORDS, acceptance[i]):
            p(f"item {i + 1} moves value but is proven by sim: decide tx or device now")
    if any(len(r) > 1 and r[1].lower().startswith("mock") for r in verify) and "mock-only" not in text:
        p("has mock proofs but no 'mock-only — real proof owed by <integration T>' line")
    if not table_rows(sec.get("backend reality", "")) and "n/a" not in sec.get("backend reality", "").lower():
        p("`## Backend reality` has no rows (write 'n/a — no backend' when that is true)")
    for row in table_rows(sec.get("backend reality", "")):
        status = " ".join(row).upper()
        if "MISSING" in status and not re.search(r"MISSING\s*→\s*\S+", " ".join(row)):
            p(f"backend row '{row[0]}' is MISSING without '→ <ticket that builds it>'")
    for n in re.findall(r"#(\d+)", sec.get("decisions applied", "")):
        if int(n) > ctx["decisions"]:
            p(f"cites DECISIONS #{n}, which does not exist")
    if sec.get("open", "").strip().lower().rstrip(".") != "none":
        p("`## Open` must say 'none'")
    design = sec.get("design", "").strip().lower()
    if design and design not in ("none", "n/a") and not table_rows(sec.get("tracking", "")):
        p("screen ticket (has ## Design) without a `## Tracking` table")
    if re.search(SIM_MODEL, sec.get("verify", "") + sec.get("acceptance", "")):
        p("pins a simulator or device model: builders use whatever simulator they claim")
    if re.search(r"(?<![\w.])@[A-Za-z][\w-]+", text):
        p("names a person (@mention): name a team or role")
    deps = [x.strip() for x in re.split(r"[,\s]+", hd["depends on"]) if x.strip() and x.strip().lower() != "none"]
    for dep in deps:
        if dep not in ctx["tickets"]:
            p(f"depends on {dep}, which is not a ticket in this spec")
        elif ctx["waves"].get(dep, 99) >= ctx["waves"].get(t, 0):
            p(f"depends on {dep}, which is not in an earlier wave")
    if hd["merge"].lower().startswith("auto"):
        if not hd["flag"] or hd["flag"].lower() == "none" or "default off" not in hd["flag"].lower():
            p("auto-merge ticket needs `Flag: <name>, default off`")
        if not acceptance or "prod safety" not in acceptance[-1].lower():
            p("auto-merge ticket's last acceptance item must be 'Prod safety (flag off)'")
        elif verify and len(verify) == len(acceptance) and not verify[-1][1].lower().startswith("unit"):
            p("'Prod safety (flag off)' is proven by unit")
        if not re.findall(r"`([^`]+)`", sec.get("touches", "")):
            p("auto-merge ticket needs `## Touches` with every existing file it may edit")
        if "mock-only" not in text:
            p("auto-merge ticket needs the 'mock-only — real proof owed by <integration T>' line")
    return out


def spec_problems(m, d: Path, only: str | None = None) -> list[str]:
    hub = m.Hub()
    problems = [f"missing {f}" for f in REQUIRED if not (d / f).exists()]
    tickets = ticket_ids(d)
    if not tickets:
        problems.append("no tickets in tickets/")
    waves = parse_waves(d)
    for t in tickets:
        if t not in waves:
            problems.append(f"{t} is in no wave of tickets/README.md")
    decisions = len(re.findall(r"(?m)^\| \d+ \|", (d / "DECISIONS.md").read_text())) if (d / "DECISIONS.md").exists() else 0
    qs = parse_questions(d / "questions.md")
    problems += [f"product question {q['id']} '{q.get('title')}' is still OPEN" for q in qs if q.get("status") == "OPEN"]
    ctx = {"m": m, "build_repos": [n for n, r in hub.cfg["repos"].items() if r.get("mode", "build") == "build"],
           "tickets": tickets, "waves": waves, "decisions": decisions}
    texts = {}
    for t in tickets:
        if only and t != only:
            continue
        path = d / "tickets" / f"{t}.md"
        texts[t] = path.read_text()
        problems += contract_problems(t, texts[t], ctx)
        cr = d / "coldread" / f"{t}.json"
        if not cr.exists():
            problems.append(f"{t}: no cold read (`hub.py coldread`)")
        else:
            c = json.loads(cr.read_text())
            if c["contract_sha"] != sha(path):
                problems.append(f"{t}: contract changed after its cold read: read it cold again")
            elif c["questions"]:
                problems.append(f"{t}: cold read raised {c['questions']} question(s)")
    # same-wave Touches overlap (parallel runs would collide)
    by_wave: dict[int, dict[str, str]] = {}
    for t in tickets:
        text = texts.get(t) or (d / "tickets" / f"{t}.md").read_text()
        for f in re.findall(r"`([^`]+)`", m.h.sections(text).get("touches", "")):
            other = by_wave.setdefault(waves.get(t, 0), {}).setdefault(f, t)
            if other != t:
                problems.append(f"{t} and {other} are both in W{waves.get(t)} and both touch {f}")
    corpus = "\n".join(texts.values()) + ((d / "PRD.md").read_text() if (d / "PRD.md").exists() else "")
    if re.search(SECURITY_WORDS, corpus):
        prd = m.h.sections((d / "PRD.md").read_text()) if (d / "PRD.md").exists() else {}
        if not prd.get("security", "").strip():
            problems.append("the spec touches money, auth, keys or personal data: PRD.md needs a `## Security` section")
    record = d / "break-it.md"
    if record.exists():
        problems += break_it_problems(record.read_text())
    return list(dict.fromkeys(problems))


DISPOSITIONS = {"fixed", "asked", "rejected", "handed"}


def break_it_problems(text: str) -> list[str]:
    """A break-it record refuses READY while a finding is undecided, or rejected without a reason.

    No record at all is not a problem: the caller skips this when break-it.md is absent.
    """
    header, rows = None, []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if cells and all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
            continue
        if header is None:
            header = [c.lower() for c in cells]
            continue
        rows.append(cells)
    if header is None:
        return ["break-it.md has no findings table"]

    def column(name: str) -> int | None:
        return header.index(name) if name in header else None

    id_at, disposition_at, reason_at = column("id"), column("disposition"), column("reason")
    if disposition_at is None:
        return ["break-it.md findings table is missing a disposition column"]

    def cell(cells: list[str], at: int | None) -> str:
        return cells[at].strip() if at is not None and at < len(cells) else ""

    problems = []
    width = len(header)
    for n, cells in enumerate(rows, 1):
        finding_id = cell(cells, id_at) or f"row {n}"
        if len(cells) != width:
            problems.append(f"break-it {finding_id}: row has {len(cells)} cells, the header has {width}")
            continue
        disposition = cell(cells, disposition_at)
        if not disposition:
            problems.append(f"break-it {finding_id}: disposition is empty")
        elif disposition.lower() not in DISPOSITIONS:
            problems.append(
                f"break-it {finding_id}: disposition '{disposition}' is not fixed, asked, rejected or handed")
        elif disposition.lower() == "rejected" and not cell(cells, reason_at):
            problems.append(f"break-it {finding_id}: rejected without a reason")
    return problems


def cmd_spec_check(a, m) -> int:
    d = m.Hub().task(a.slug)
    problems = spec_problems(m, d, a.ticket)
    if problems:
        print("SPEC NOT READY:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    s = m.h.read_flat(d / "state.yaml")
    if not a.ticket and s.get("stage") != "READY":
        s["stage"] = "READY"
        m.h.write_flat(d / "state.yaml", s)
        m.journal(d, "shipped", "spec-check passed: READY")
    print(f"SPEC READY {a.slug}" + (f" · {a.ticket}" if a.ticket else ""))
    return 0


# ---------------------------------------------------------------- probes

def load_env(path: Path) -> dict:
    env = {}
    for line in path.read_text().splitlines():
        mm = re.match(r"^\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*)$", line)
        if mm:
            env[mm.group(1)] = mm.group(2).strip().strip("'\"")
    return env


def redact(text: str, secrets: list[str]) -> str:
    for s in sorted({s for s in secrets if len(s) >= 6}, key=len, reverse=True):
        text = text.replace(s, "[REDACTED]")
    return SECRET_KEYS.sub(lambda mm: mm.group(1) + '"[REDACTED]"', text)


def cmd_probe(a, m) -> int:
    """GET one upstream URL with dev keys held inside this script; save the redacted payload as evidence."""
    d = m.Hub().task(a.slug)
    url = urllib.parse.urlsplit(a.url)
    if url.scheme not in ("https", "http") or (url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1")):
        raise m.h.Fail("probes call https URLs (or http on localhost) only")
    env = load_env(Path(a.env_file).expanduser()) if a.env_file else {}
    headers, secret_values = {}, list(env.values())

    def fill(s: str) -> str:
        return re.sub(r"\$\{(\w+)\}", lambda mm: env.get(mm.group(1), ""), s)

    for hv in a.header or []:
        k, _, v = hv.partition(":")
        headers[k.strip()] = fill(v.strip())
        secret_values.append(headers[k.strip()].split()[-1] if headers[k.strip()] else "")
    req = urllib.request.Request(fill(a.url), headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            status, body = resp.status, resp.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read().decode(errors="replace")
    except urllib.error.URLError as e:
        raise m.h.Fail(f"probe failed: {e.reason}")
    out = d / "probes" / f"{a.name}.json"
    out.parent.mkdir(exist_ok=True)
    record = {"url": redact(a.url, secret_values), "method": "GET", "status": status,
              "at": dt.datetime.now().isoformat(timespec="seconds"), "body": redact(body, secret_values)}
    out.write_text(json.dumps(record, indent=2))
    m.journal(d, "found", f"probe {a.name}: GET {record['url']} → {status}")
    print(f"PROBE {a.name} {status} → {out}")
    return 0


# ---------------------------------------------------------------- figma shards

def cmd_figma_shards(a, m) -> int:
    """Deterministic shard plan from Figma metadata XML: one shard per section (split at --max frames)."""
    d = m.Hub().task(a.slug)
    root = ET.fromstring(Path(a.metadata).read_text())
    pages = [root] if root.tag != "document" else list(root)
    shards: list[tuple[str, list[tuple[str, str]]]] = []
    for page in pages:
        loose = []
        for node in page:
            kind, nid, name = node.tag.lower(), node.get("id", ""), node.get("name", "")
            if kind == "section":
                frames = [(c.get("id", ""), c.get("name", "")) for c in node if c.tag.lower() == "frame"]
                for i in range(0, len(frames), a.max):
                    shards.append((f"{name}" + (f" ({i // a.max + 1})" if len(frames) > a.max else ""), frames[i:i + a.max]))
            elif kind == "frame":
                loose.append((nid, name))
        for i in range(0, len(loose), a.max):
            shards.append((f"{page.get('name', 'page')} loose ({i // a.max + 1})", loose[i:i + a.max]))
    out = d / "figma" / "shards.md"
    out.parent.mkdir(exist_ok=True)
    lines = ["# Figma shards", "", "| Shard | Section | Frames (node ids) |", "|---|---|---|"]
    for i, (name, frames) in enumerate(shards, 1):
        lines.append(f"| {i} | {name} | " + ", ".join(f"{fid} {fname}" for fid, fname in frames) + " |")
    out.write_text("\n".join(lines) + "\n")
    print(f"SHARDS {len(shards)} → {out}")
    return 0


# ---------------------------------------------------------------- ticket link and kickoffs

def cmd_ticket(a, m) -> int:
    """Rename a draft ticket id to its tracker id everywhere in the task (file, waves, depends-on, clarify)."""
    d = m.Hub().task(a.slug)
    old, new = d / "tickets" / f"{a.draft}.md", d / "tickets" / f"{a.tracker_id}.md"
    if not old.exists():
        raise m.h.Usage(f"no ticket {a.draft}")
    if new.exists():
        raise m.h.Usage(f"{a.tracker_id} already exists")
    # An id rename changes no rule: every cold read valid before it stays valid after it.
    valid = []
    for t in ticket_ids(d):
        cr = d / "coldread" / f"{t}.json"
        if cr.exists() and json.loads(cr.read_text())["contract_sha"] == sha(d / "tickets" / f"{t}.md"):
            valid.append(t)
    pattern = re.compile(rf"(?<![\w-]){re.escape(a.draft)}(?![\w-])")
    for f in d.rglob("*.md"):
        text = f.read_text()
        if pattern.search(text):
            f.write_text(pattern.sub(a.tracker_id, text))
    old.rename(new)
    cold = d / "coldread" / f"{a.draft}.json"
    if cold.exists():
        cold.rename(d / "coldread" / f"{a.tracker_id}.json")
    for t in valid:
        t = a.tracker_id if t == a.draft else t
        cr = d / "coldread" / f"{t}.json"
        data = json.loads(cr.read_text())
        data["contract_sha"] = sha(d / "tickets" / f"{t}.md")
        cr.write_text(json.dumps(data))
    m.journal(d, "decided", f"ticket {a.draft} is now {a.tracker_id}")
    print(f"LINKED {a.draft} → {a.tracker_id}")
    return 0


def cmd_kickoffs(a, m) -> int:
    d = m.Hub().task(a.slug)
    waves = parse_waves(d)
    hub = m.Hub()
    for t in sorted(ticket_ids(d), key=lambda t: (waves.get(t, 99), t)):
        text = (d / "tickets" / f"{t}.md").read_text()
        repo = header(text)["repo"]
        title = re.match(r"^#\s+\S+\s+[—-]\s+(.+)$", text.splitlines()[0])
        words = " ".join((title.group(1) if title else t).split()[:5]).lower()
        path = hub.cfg["repos"].get(repo, {}).get("path", "?")
        print(f"W{waves.get(t, '?')} {repo} ({path}): /harness:build {t} --hub {a.slug} — title this session \"{t} · {words}\"")
    return 0


# ---------------------------------------------------------------- repo reality

def cmd_reality(a, m) -> int:
    """Run the cold reader against a registered repo and write its table into the contract.

    The reader is a command (`--reader` or `HARNESS_COLD_READER`). It is given the checkout
    path and the contract path, and prints the table. This command does not judge the table;
    the ready-marker checker does, and that checker never calls a model.
    """
    import os
    import shlex
    import subprocess

    hub = m.Hub()
    repo = Path(hub.repo(a.repo)["path"])
    contract = Path(a.contract).expanduser()
    if not contract.is_file():
        raise m.h.Usage(f"no contract at {contract}")
    reader = (a.reader or os.environ.get("HARNESS_COLD_READER", "")).strip()
    if not reader:
        raise m.h.Usage("hub reality needs a cold reader: pass --reader or set HARNESS_COLD_READER")
    proc = subprocess.run([*shlex.split(reader), str(repo), str(contract)], capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip() or "cold reader failed"
        raise m.h.Fail(detail)
    table = proc.stdout.strip()
    if not table:
        raise m.h.Fail("cold reader printed no repo reality table")
    import reality
    contract.write_text(reality.upsert_repo_reality(contract.read_text(), table))
    print(f"REALITY {contract}")
    return 0


# ---------------------------------------------------------------- CLI

def register(sub, m) -> None:
    def bind(fn):
        return lambda a: fn(a, m)

    s = sub.add_parser("stage", help="show or set a spec task's stage")
    s.add_argument("slug")
    s.add_argument("stage", nargs="?")
    s.set_defaults(fn=bind(cmd_stage))

    s = sub.add_parser("question", help="product questions: add, list (the one ASK batch), answer, default")
    s.add_argument("action", choices=["add", "list", "answer", "default"])
    s.add_argument("slug")
    s.add_argument("qid", nargs="?")
    s.add_argument("--title")
    s.add_argument("--context")
    s.add_argument("--options")
    s.add_argument("--recommend")
    s.add_argument("--answer")
    s.add_argument("--source")
    s.set_defaults(fn=bind(cmd_question))

    s = sub.add_parser("reality", help="run the cold reader and write ## Repo reality into a contract")
    s.add_argument("repo", help="registered repo the reader checks")
    s.add_argument("contract", help="contract file to update")
    s.add_argument("--reader", help="cold reader command; it prints the table (or set HARNESS_COLD_READER)")
    s.set_defaults(fn=bind(cmd_reality))

    s = sub.add_parser("coldread", help="record a cold reader's report for a ticket (pinned to the contract hash)")
    s.add_argument("slug")
    s.add_argument("ticket")
    s.add_argument("--file", required=True)
    s.set_defaults(fn=bind(cmd_coldread))

    s = sub.add_parser("spec-check", help="the spec gate: exit 0 only when every ticket can be built unasked")
    s.add_argument("slug")
    s.add_argument("--ticket", help="check one ticket (before marking it ready in a tracker)")
    s.set_defaults(fn=bind(cmd_spec_check))

    s = sub.add_parser("probe", help="GET one upstream URL with keys held in-script; save redacted payload")
    s.add_argument("slug")
    s.add_argument("name", help="evidence name: probes/<name>.json")
    s.add_argument("--url", required=True)
    s.add_argument("--env-file", help="deny-listed dev secrets file; values fill ${VAR} and are redacted")
    s.add_argument("--header", nargs="*", help='e.g. "Authorization: Bearer ${API_KEY}"')
    s.set_defaults(fn=bind(cmd_probe))

    s = sub.add_parser("figma-shards", help="shard plan from Figma metadata XML → figma/shards.md")
    s.add_argument("slug")
    s.add_argument("--metadata", required=True)
    s.add_argument("--max", type=int, default=8, help="frames per shard")
    s.set_defaults(fn=bind(cmd_figma_shards))

    s = sub.add_parser("ticket", help="rename a draft ticket id to its tracker id across the task")
    s.add_argument("action", choices=["link"])
    s.add_argument("slug")
    s.add_argument("draft")
    s.add_argument("tracker_id")
    s.set_defaults(fn=bind(cmd_ticket))

    s = sub.add_parser("kickoffs", help="print /harness:build kickoff pointers in wave order")
    s.add_argument("slug")
    s.set_defaults(fn=bind(cmd_kickoffs))
