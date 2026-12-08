"""Phase 0 of an investigate run: check the Diagnosis and record the owner's answer at the gate (ADR 0006).

`h` is the harness module, passed in the way `learn` takes it.
"""
from __future__ import annotations

import hashlib
import re

KIND = "investigate"
VERDICTS = ("fix", "not-code", "cannot-reproduce", "elsewhere")
ANSWERS = ("go", "redirect", "stop")
DRAFT = "draft-contract.md"  # an `elsewhere` run's contract for the other repo

# Lenient about markdown around the label, so a second, bolded verdict is still counted.
_LABEL = r"^[\s>#*_-]*{}[*_]*\s*:(.*)$"
VERDICT_LINE = re.compile(_LABEL.format("verdict"), re.IGNORECASE)
DEPLOYED_LINE = re.compile(_LABEL.format("deployed(?: sha)?"), re.IGNORECASE)
SHA = re.compile(r"^[0-9a-f]{7,40}$")
EVIDENCE_REF = re.compile(r"(?<![\w./-])((?:evidence/[\w.@+/-]*[\w@+-])|inputs\.md)(?::(\d+)(?:-(\d+))?)?")
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
TABLE_RULE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
HEADING = re.compile(r"^\s*#{1,6}\s")


def builds(verdict: str, gate: str) -> bool:
    """Whether this Verdict, with the owner's answer, goes on to a build and a PR."""
    return verdict == "fix" or (verdict == "cannot-reproduce" and gate == "go")


def investigates(state: dict) -> bool:
    return state.get("kind") == KIND


def unfenced(text: str) -> str:
    """The text without fenced blocks and HTML comments: a quoted log is not a claim."""
    text = re.sub(r"(?s)<!--.*?-->", "", text)
    out, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced:
            out.append(line)
    return "\n".join(out)


def labelled(pattern: re.Pattern, text: str) -> list[str]:
    return [m.group(1).strip(" *_`") for m in map(pattern.match, text.splitlines()) if m]


def claims(section: str) -> list[str]:
    """One claim per bullet, table row or paragraph."""
    out: list[str] = []
    buf: list[str] = []

    def flush():
        if buf:
            out.append(" ".join(l.strip() for l in buf))
            buf.clear()

    lines = section.splitlines()
    for i, line in enumerate(lines):
        if not line.strip() or HEADING.match(line):
            flush()
        elif line.lstrip().startswith("|"):
            flush()
            header = i + 1 < len(lines) and TABLE_RULE.match(lines[i + 1])
            if not header and not TABLE_RULE.match(line):
                out.append(line.strip())
        else:
            if BULLET.match(line):
                flush()
            buf.append(line)
    flush()
    return out


def citation_problems(h, r, claim: str) -> list[str]:
    """A claim cites a file in the run's evidence (or inputs.md), or a `file:line` in the tree."""
    found, bad = False, []

    def evidence(m: re.Match) -> str:
        nonlocal found
        rel, first, last = m.group(1), m.group(2), m.group(3)
        path = r.dir / rel
        real = path.resolve()
        inside = (real == (r.dir / "inputs.md").resolve()
                  or real.is_relative_to((r.dir / "evidence").resolve()))
        if not (inside and path.is_file()):
            if first and (r.root / rel).is_file():
                return m.group(0)  # the repo's own file of that name: checked with the tree below
            bad.append(f"{m.group(0)} is not in the run folder")
        elif first and not 1 <= int(first) <= int(last or first) <= len(path.read_text(errors="replace").splitlines()):
            bad.append(f"{m.group(0)} is past the end of that file")
        else:
            found = True
        return " "

    rest = EVIDENCE_REF.sub(evidence, claim)
    cites, missing = h.find_citations(r.root, rest)
    bad += [f"{m} is not in the tree" for m in missing]
    short = claim if len(claim) <= 80 else claim[:77] + "..."
    if bad:
        return [f"claim \"{short}\": {b}" for b in bad]
    if not (found or cites):
        return [f"claim \"{short}\" has no citation (an evidence file, or file:line)"]
    return []


def read(r) -> tuple[str, str, str]:
    """The Diagnosis text without quotes, its verdict and its deployed sha ('' when not exactly one)."""
    path = r.dir / "diagnosis.md"
    text = unfenced(path.read_text()) if path.exists() else ""
    verdicts, shas = labelled(VERDICT_LINE, text), labelled(DEPLOYED_LINE, text)
    verdict = verdicts[0] if len(verdicts) == 1 and verdicts[0] in VERDICTS else ""
    sha = shas[0] if len(shas) == 1 and SHA.match(shas[0]) else ""
    return text, verdict, sha


def contract_problems(h, r, needed_by: str = "Verdict fix") -> list[str]:
    path = r.dir / "contract.md"
    if not path.exists():
        return [f"{needed_by} needs the ticket contract at {path}"]
    text = path.read_text()
    n = len(h.parse_contract(text)["acceptance"])
    out = [] if 2 <= n <= 6 else [h.count_problem("contract.md", n)]
    s = r.state()
    if s.get("no_reality_check") != "true":
        out += h.reality.reality_problems(text, r.main, ref=s["base_sha"])
    return out


def problems(h, r) -> list[str]:
    path = r.dir / "diagnosis.md"
    if not path.exists():
        return [f"missing {path} (see references/run-files.md)"]
    text, verdict, sha = read(r)
    out = []
    verdicts = labelled(VERDICT_LINE, text)
    wanted = f"write one line `Verdict: <{' | '.join(VERDICTS)}>`"
    if not verdicts:
        out.append(f"no Verdict: {wanted}")
    elif len(verdicts) > 1:
        out.append(f"{len(verdicts)} Verdict lines: {wanted}")
    elif not verdict:
        out.append(f"unknown Verdict `{verdicts[0]}`: {wanted}")
    if verdict != "not-code" and not sha:
        out.append("needs one line `Deployed: <sha>`, the 7-40 hex characters of the deployed commit")
    sections = h.sections(text)
    needed = ["evidence"] if verdict == "cannot-reproduce" else ["cause", "evidence"]
    for name in ("cause", "evidence"):
        found = claims(sections.get(name, ""))
        if name in needed and not found:
            out.append(f"## {name.title()} is empty")
        for claim in found:
            out += citation_problems(h, r, claim)
    if verdict == "fix":
        if not sections.get("reproduction", "").strip():
            out.append("## Reproduction is empty: say which check fails because of the Incident")
        out += contract_problems(h, r)
    return out


def fingerprint(r) -> str:
    """What the cold read covered: the Diagnosis and the contract written from it."""
    digest = hashlib.sha256()
    for name in ("diagnosis.md", "contract.md"):
        path = r.dir / name
        body = path.read_bytes() if path.exists() else b""
        digest.update(f"{name}:{len(body)}:".encode() + body)
    return digest.hexdigest()


def cold_read_problems(h, r) -> list[str]:
    reads = [rv for rv in h.load_reviews(r) if rv["kind"] == "diagnosis"]
    if not reads:
        return ["no plan-reviewer review of the Diagnosis is recorded (a review of kind `diagnosis`)"]
    out = [f"{f['id']} {f['severity']} open: {f.get('summary', '')}" for rv in reads for f in rv["findings"]
           if f["status"] == "open" and f["severity"] in ("P1", "P2")]
    if reads[-1].get("diagnosis") != fingerprint(r):
        out.append("diagnosis.md or contract.md changed after the plan-reviewer read it: dispatch it again")
    return out


def build_problems(h, r) -> list[str]:
    """Why an investigate run may not build yet. Empty for every other run."""
    s = r.state()
    if not investigates(s):
        return []
    if s.get("gate") != "go":
        return [f"diagnosis gate: the owner has not said go (`harness owner {r.key} go \"<their words>\"`)"]
    if not builds(s.get("verdict", ""), "go"):
        return [f"diagnosis gate: Verdict {s.get('verdict')} ends without a build"]
    return []


def ending(r) -> str:
    """The Verdict that ends this run without a PR, or '' while it builds."""
    s = r.state()
    if not investigates(s):
        return ""
    verdict = s.get("verdict", "") if s.get("gate") else read(r)[1]
    return "" if builds(verdict, s.get("gate", "")) else verdict


def answer_problems(h, r) -> list[str]:
    """For a run ending without a PR: a checked Diagnosis, and the owner's answer to that very text."""
    s = r.state()
    out = problems(h, r)
    if s.get("gate") not in ("go", "stop"):
        out.append(f"diagnosis gate: the owner has not answered go or stop "
                   f"(`harness owner {r.key} go|stop \"<their words>\"`)")
    elif (r.dir / "diagnosis.md").exists() and s.get("gate_read") != fingerprint(r):
        out.append("diagnosis.md or contract.md changed after the owner answered: pass the gate again")
    return out


def unchanged_problems(r) -> list[str]:
    """A run ending without a PR leaves this repo as it found it."""
    s = r.state()
    out = []
    if r.root.exists() and r.head() != s["base_sha"]:
        out.append("this Verdict means no change in this repo, but the run's branch has commits")
    if s.get("pr"):
        out.append(f"this Verdict means no change in this repo, but the run has a PR: {s['pr']}")
    return out


def ending_handoff_problems(h, r, verdict: str) -> list[str]:
    path = r.dir / "handoff.md"
    if not path.exists():
        return []  # the handoff shape check says so
    text = path.read_text()
    sections = h.sections(text)
    if verdict == "not-code":
        if sections.get("needs you", "").strip() == h.NOTHING_LINE:
            return ["a not-code handoff lists the owner's steps under `## Needs you`"]
    elif verdict == "cannot-reproduce":
        if not sections.get("evidence so far", "").strip():
            return ["a cannot-reproduce handoff needs `## Evidence so far`"]
    elif verdict == "elsewhere":
        draft = r.dir / DRAFT
        if not draft.exists():
            return [f"missing {draft}: the draft contract for the other repo"]
        body = draft.read_text()
        out = [] if DRAFT in text else [f"the handoff does not point to {DRAFT}"]
        if not re.search(r"(?m)^Repo:[ \t]*[^\s<·]", body):
            out.append(f"{DRAFT} needs a `Repo:` line naming the repo it is for")
        n = len(h.parse_contract(body)["acceptance"])
        return out if 2 <= n <= 6 else out + [h.count_problem(DRAFT, n)]
    return []


def disclosure_problems(r, handoff: str) -> list[str]:
    """A fix built on a Reproduction nobody saw fail has to say so."""
    if r.state().get("reproduction") != "not-verified":
        return []
    if re.search(r"(?im)reproduction\b.*\bnot[- ]verified", handoff):
        return []
    return ["the handoff must disclose it, on one line: the Reproduction is not-verified"]


def answer(h, r, kind: str, words: str) -> None:
    """Apply the owner's answer at the gate. `go` is refused until the Diagnosis is checked and read cold."""
    s = r.state()
    if not investigates(s):
        raise h.Usage(f"{r.key} is not an investigate run: `{kind}` answers a diagnosis gate")
    if s.get("status") == "delivered":
        raise h.Usage(f"{r.key} is delivered; report a problem with `harness owner {r.key} fix`")
    if kind == "go":
        refused = problems(h, r) + cold_read_problems(h, r)
        if read(r)[1] == "cannot-reproduce":
            refused += contract_problems(h, r, "go on cannot-reproduce")
        if refused:
            raise h.Fail("diagnosis gate: " + "; ".join(refused))
    _, verdict, sha = read(r)
    approved = kind == "go" and builds(verdict, kind)
    values = {"gate": kind, "verdict": verdict, "deployed_sha": sha, "gate_read": fingerprint(r),
              "reproduction": "not-verified" if approved and verdict == "cannot-reproduce" else "",
              "closed_verdict": "",
              "contract": str(r.dir / "contract.md") if approved else "",
              "waiting": "", "waiting_reason": "", "waiting_since": ""}
    if kind == "stop":
        values["status"] = "stopped"
    elif s.get("status") == "stopped":
        values["status"] = "intake"
    r.set(**values)
    r.journal("decided", f"diagnosis gate: owner {kind} (Verdict {verdict or '-'}): {words}")


def cmd_diagnosis(a, h) -> int:
    r = h.Run(a.key).require()
    if not investigates(r.state()):
        raise h.Usage(f"{r.key} is not an investigate run (`harness init {r.key} --investigate`)")
    found = problems(h, r)
    if found:
        print("DIAGNOSIS INVALID:\n" + "\n".join(f"  - {p}" for p in found))
        return 1
    print(f"DIAGNOSIS OK · Verdict {read(r)[1]}")
    return 0


def register(sub, h) -> None:
    s = sub.add_parser("diagnosis", help="check an investigate run's diagnosis.md and its contract")
    s.add_argument("key")
    s.add_argument("action", choices=["check"])
    s.set_defaults(fn=lambda a: cmd_diagnosis(a, h))
