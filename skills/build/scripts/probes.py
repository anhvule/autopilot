"""Probes: the only way phase 0 of an investigate run reads production.

`harness probe <T> <name> "<query>"` runs a script from `[probes]`, which holds its own key. The output is
scrubbed in memory before any of it is written or shown, saved under `evidence/`, journaled and counted.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import re
import shlex
import subprocess

import core
import diagnosis
from secret_text import redact_auth, root_secret_files

SLOT = "{query}"
HEADER = "# harness probe"
CHARS_PER_TOKEN = 4  # an estimate: the budget bounds what Probes put in front of the model
TIMEOUT = 120
PASTED_MIN = 24  # a shorter line of output can be quoted by chance
PASTED_WINDOW = 80  # a longer line is also caught in part

_SECRET_NAME = r"(?:pass(?:word|wd)?|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credential|cookie|session[_-]?id|signature|auth(?!or(?!iz)))"
_PATTERNS = (
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "***"),
    (re.compile(r"(?im)^((?:set-)?cookie\s*:\s*).*$"), r"\1***"),
    (re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]*"), "***"),  # JWT
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "***"),
    (re.compile(r"\b(?:gh[pousr]_\w{20,}|github_pat_\w{20,}|xox[abposr]-[\w-]{10,}|(?:sk|rk|pk)[-_][\w-]{16,}"
                r"|AIza[\w-]{30,}|sntry[su]_[\w+/=-]{20,})"), "***"),
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://[^/\s:@'\"]*:)[^/\s@'\"]+(@)", re.I), r"\1***\2"),  # URL password
    # name=value, name: value and "name": "value", where the name says it is a secret
    (re.compile(rf"(?i)([\w.-]*{_SECRET_NAME}[\w.-]*[\"']?\s*[=:]\s*)(\"[^\"\n]*\"|'[^'\n]*'|(?!\*\*\*)[^\s,;&\"'}}]+)"),
     r"\1***"),
)
_ENV_NAME = re.compile(rf"(?i){_SECRET_NAME}|_KEY$|_DSN$|DATABASE_URL")


def known_values(r) -> list[str]:
    """Secrets the harness can name: secret-looking env vars and the values in the repo's secret files."""
    values = [v for name, v in os.environ.items() if _ENV_NAME.search(name)]
    values += [value for ad in core.all_adapters() for value in ad.secret_values(r)]
    copied = [c for c in r.config["worktree"]["copy"]
              if core.is_secret(c, r.config["secrets"]["patterns"]) and (r.main / c).is_file()]
    for name in {*root_secret_files(r.main), *copied}:
        for line in (r.main / name).read_text(errors="replace").splitlines():
            _, sep, value = line.partition("=")
            if sep and not line.lstrip().startswith("#"):
                values.append(value.strip().strip("\"'"))
    # Short values and paths (SSH_AUTH_SOCK) are not secrets worth blanking.
    return sorted({v for v in values if len(v) >= 8 and not v.startswith("/")}, key=len, reverse=True)


def scrub(r, text: str) -> str:
    for value in known_values(r):
        text = text.replace(value, "***")
    text = redact_auth(text)
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


def in_phase0(state: core.State) -> bool:
    """Investigating, and the owner's go has not started a build."""
    if not diagnosis.investigates(state):
        return False
    return not (state.gate == "go" and diagnosis.builds(state.verdict, "go"))


def command(r, name: str, query: str) -> list[str]:
    declared = r.config.get("probes") or {}
    known = ", ".join(sorted(declared)) or "none"
    if name not in declared:
        raise core.Usage(f"unknown probe `{name}` (declared in [probes]: {known})")
    if not re.fullmatch(r"[\w-]+", name):
        raise core.Usage(f"probe name `{name}`: letters, digits, `_` and `-` only (it names the evidence file)")
    words = shlex.split(str(declared[name]))
    if not any(SLOT in word for word in words):
        raise core.Usage(f"[probes] {name} has no {SLOT} slot")
    if query.startswith("-") and SLOT in words:
        raise core.Usage("a query may not start with `-`: the probe would read it as an option")
    # No shell: the query stays inside the argument that holds the slot.
    return [word.replace(SLOT, query) for word in words]


def limits(r) -> tuple[int, int]:
    cfg = r.config["investigate"]
    return int(cfg["max_probes"]), int(cfg["token_budget"])


def end_phase0(r, reason: str) -> None:
    """Set the Verdict to cannot-reproduce, keeping whatever the Diagnosis already says."""
    path = r.dir / "diagnosis.md"
    verdict = "Verdict: cannot-reproduce"
    if path.exists():
        lines, fenced = [], False
        for line in path.read_text().splitlines():
            if line.lstrip().startswith(("```", "~~~")):
                fenced = not fenced
            if fenced or not diagnosis.VERDICT_LINE.match(line):
                lines.append(line)
        at = 1 if lines and lines[0].startswith("# ") else 0
        lines[at:at] = ["", verdict] if at else [verdict, ""]
        text = "\n".join(lines).rstrip() + "\n"
    else:
        sha = r.state().deployed_sha
        cites = [f"- Output of one probe call (evidence/{p.name})" for p in probe_files(r)]
        text = (f"# {r.key} diagnosis\n\n{verdict}\n" + (f"Deployed: {sha}\n" if sha else "")
                + "\n## Evidence\n" + "\n".join(cites or ["- What the owner reported (inputs.md)"]) + "\n")
    path.write_text(text + f"\n## Probe cap\nPhase 0 hit the probe cap: {reason}.\n")
    r.set(probe_cap=reason)
    r.journal("decided", f"probe cap hit ({reason}): Verdict cannot-reproduce")


def probe_files(r) -> list:
    found = []
    for path in sorted((r.dir / "evidence").glob("*-*.txt")):
        with path.open(errors="replace") as f:
            if f.readline().startswith(HEADER):
                found.append(path)
    return found


def pasted_problems(r, text: str, where: str) -> list[str]:
    """The PR body, handoff and draft contract describe evidence; they never carry it."""
    flat = " ".join(text.split())
    for path in probe_files(r):
        for line in path.read_text(errors="replace").splitlines()[1:]:
            line = " ".join(line.split())
            step = PASTED_WINDOW // 2
            parts = [line[i:i + step] for i in range(0, len(line) - step + 1, step)] if len(line) > PASTED_WINDOW else [line]
            # Two windows in a row are what a pasted stretch of PASTED_WINDOW characters must contain.
            if len(parts) > 1:
                parts = [a + b for a, b in zip(parts, parts[1:])]
            if len(line) >= PASTED_MIN and any(part in flat for part in parts):
                return [f"{where} pastes raw probe output from evidence/{path.name}: describe it instead"]
    return []


def cap_disclosure_problems(r, handoff: str) -> list[str]:
    if not r.state().probe_cap or re.search(r"(?i)probe (cap|budget)", handoff):
        return []
    return ["the handoff must say that the probe cap was hit"]


def next_number(r) -> int:
    taken = [int(m.group(1)) for p in (r.dir / "evidence").glob("*") if (m := re.match(r"(\d+)-", p.name))]
    return max(taken, default=0) + 1


def call(r, name: str, query: str) -> int:
    argv = command(r, name, query)
    s = r.state()
    if not in_phase0(s) or s.status not in core.ACTIVE_STATUSES:
        raise core.Fail(f"probes belong to phase 0 of an active investigate run; {r.key} is not in it")
    max_probes, budget = limits(r)
    calls, tokens = s.probe_calls, s.probe_tokens
    shown = scrub(r, query)
    if over_cap(r, f"probe {name} {shown!r}"):
        return 3
    r.set(probe_calls=calls + 1)  # counted before it runs, so an interrupted call is not free
    try:
        p = subprocess.run(argv, cwd=r.main, capture_output=True, text=True, errors="replace", timeout=TIMEOUT)
        out, code = p.stdout + (f"\n--- stderr ---\n{p.stderr}" if p.stderr else ""), p.returncode
    except subprocess.TimeoutExpired:
        out, code = f"timed out after {TIMEOUT}s", 124
    except OSError as e:
        out, code = f"could not run: {e.strerror}", 127
    out = scrub(r, out)
    room = (budget - tokens) * CHARS_PER_TOKEN
    if len(out) > room:
        out = out[:room] + "\n[truncated: the probe token budget is used up]"
    used = tokens + -(-min(len(out), room) // CHARS_PER_TOKEN)
    evidence = r.dir / "evidence" / f"{next_number(r)}-{name}.txt"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(f"{HEADER} {name} · exit {code} · query: {' '.join(shown.split())}\n{out.rstrip()}\n")
    r.set(probe_tokens=used)
    rel = evidence.relative_to(r.dir)
    r.journal("decided", f"probe {name} {shown!r} exit {code} → {rel}")
    print(f"PROBE {name} exit {code} → {evidence}\n"
          f"{calls + 1}/{max_probes} probes · {used}/{budget} tokens")
    if calls + 1 >= max_probes or used >= budget:
        print("That was the last probe: another call ends phase 0 as cannot-reproduce.")
    return 0 if code == 0 else 1


def over_cap(r, what: str) -> bool:
    """Whether phase 0 has used up its calls or its tokens. The first call past either ends it. `what` is that call:
    a Probe, or a try of the ladder (ladder.py), which counts against the same cap."""
    s = r.state()
    max_probes, budget = limits(r)
    reason = s.probe_cap
    if not reason and s.probe_calls >= max_probes:
        reason = f"{s.probe_calls} of {max_probes} probe calls used"
    elif not reason and s.probe_tokens >= budget:
        reason = f"{s.probe_tokens} of {budget} probe tokens used"
    if not reason:
        return False
    if not s.probe_cap:
        end_phase0(r, reason)
    r.journal("decided", f"{what} refused: probe cap")
    print(f"STOP probe cap hit: {reason}. Phase 0 ends with Verdict cannot-reproduce; "
          f"{r.dir / 'diagnosis.md'} keeps the Diagnosis so far.\n"
          "Tell the owner the cap was hit: finish the cold read, then the gate.")
    return True


def spend(r, output: str, what: str) -> str:
    """Count a call's output against the token budget. Gives the line that says how much of the cap is used."""
    s = r.state()
    max_probes, budget = limits(r)
    used = s.probe_tokens + -(-len(output) // CHARS_PER_TOKEN)
    r.set(probe_tokens=used)
    last = s.probe_calls >= max_probes or used >= budget
    return (f"{s.probe_calls}/{max_probes} {what} · {used}/{budget} tokens"
            + ("\nThat was the last one: another call ends phase 0 as cannot-reproduce." if last else ""))


@contextlib.contextmanager
def one_at_a_time(r):
    """One call at a time, so parallel calls cannot pass the cap together."""
    with (r.dir / ".probe.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def cmd_probe(a) -> int:
    r = core.Run(a.key).require()
    with one_at_a_time(r):
        return call(r, a.name, a.query)


def register(sub) -> None:
    s = sub.add_parser("probe", help="read production through a [probes] script (investigate runs, phase 0)")
    s.add_argument("key")
    s.add_argument("name")
    s.add_argument("query")
    s.set_defaults(fn=cmd_probe)
