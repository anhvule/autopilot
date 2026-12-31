"""The control ref of an investigate run: a commit believed good, where the Reproduction has to pass (bug-reproduction 02).

`prove --reproduction --good <ref>` runs in phase 0, before any fix exists: red on the deployed ref, green on the control
ref. Its rows live in `verify/control.jsonl`, apart from the run's Proofs, because neither tree is the run's build (ADR
0005). A fix still owes the Reproduction on its own tree. Once both halves were seen, the Diagnosis names the Culprit from
the diff between the two refs, or says that the diff did not settle it.
"""
from __future__ import annotations

import json
import re

import core
import diagnosis

ITEM = "A1"  # the contract's first item is the Reproduction, and in phase 0 there is no intent.md to look it up in
WHERE = "the control ref"
ALSO_PRESENT = "also present"
NOT_APPLICABLE = "not-applicable"
UNSETTLED = re.compile(r"(?i)^the diff did not settle it\b")
# The Diagnosis's own word on it: `Control: not applicable, <why>`, or `Control: applicable, <why>`.
CONTROL_LINE = re.compile(r"(?i)^[\s>#*_-]*control[*_]*\s*:[\s*_`]*(not[ -])?applicable\b[\s*_`,:;.–—-]*(.*)$")
SAY = ("write one line `Control: not applicable, <why, in one sentence>`, or `Control: applicable, <why the control ref "
       "has the feature all the same>`")


def _path(r):
    return r.dir / "verify" / "control.jsonl"


def _append(r, row: dict) -> None:
    with _path(r).open("a") as f:
        f.write(json.dumps(row) + "\n")


def latest(r) -> dict:
    """The last try against this deployed ref since the last redirect, or {}."""
    path = _path(r)
    lines = path.read_text().splitlines() if path.exists() else []
    row = json.loads(lines[-1]) if lines else {}
    return row if row.get("deployed", {}).get("sha") == r.state().deployed_sha else {}


def forget(r) -> None:
    """A redirect sent that Diagnosis back, and its Reproduction with it. The rows and logs stay."""
    if latest(r):
        _append(r, {"redirected": core.now()})


def diff_command(row: dict) -> str:
    return f"git diff {row['control']['sha'][:12]} {row['deployed']['sha'][:12]}"


def check_args(r, a, method: str) -> None:
    if not a.reproduction:
        raise core.Usage("--good names the control ref of a Reproduction: pass --reproduction")
    s = r.state()
    if not diagnosis.investigates(s):
        raise core.Usage(f"{r.key} is not an investigate run: only an Incident has a control ref")
    for flag, given in (("--forward-port", a.forward_port), ("--owner-fix", a.owner_fix is not None),
                        ("--companion", a.companion), ("--evidence", a.evidence), ("--result", a.result)):
        if given:
            raise core.Usage(f"--good decides by running --cmd on two refs; drop {flag}")
    if not a.cmd:
        raise core.Usage("--good needs --cmd \"<the check>\"")
    if a.item != ITEM:
        raise core.Usage(f"the Reproduction is the contract's first item: prove {ITEM}")
    diagnosis.check_command(a, method, WHERE)
    if s.gate in ("go", "stop"):
        raise core.Fail(f"the owner answered the gate with {s.gate}, and --good is for phase 0: "
                        "prove the Reproduction on the fix, without --good")
    if not s.deployed_sha:
        raise core.Fail(f"no deployed ref: `harness init {r.key} --deployed <ref>`")


def prove(r, a) -> int:
    """`prove --reproduction --good <ref>`: red on the deployed ref, green on the control ref."""
    method = a.method.split(":")[0]
    check_args(r, a, method)
    deployed_sha, good = r.state().deployed_sha, diagnosis.resolve_ref(r, a.good)
    if not good:
        raise core.Usage(f"--good {a.good}: git does not know that ref")
    if good == deployed_sha:
        raise core.Usage(f"--good {a.good} is the deployed ref itself")
    ad = core.adapter(r)
    redact = core.adapter_redact(ad, r)
    scrub = redact or (lambda text: text)
    regex = r.config["commands"].get("tests_ran_regex", "") if method in ("unit", "e2e") else ""
    step, logs = core.METHOD_STEP[method], r.dir / "verify"
    deployed, note = diagnosis.run_on_deployed(
        r, a, logs / f"{ITEM}-deployed-{deployed_sha[:12]}.log", regex, ad, step, redact)
    control, result = {"sha": good, "ref": a.good, "result": "not-run"}, "not-verified"
    if not note:  # it failed there, so the other half can say something
        ran, note = diagnosis.run_on_ref(r, a.cmd, logs / f"{ITEM}-control-{good[:12]}.log", regex, ad, step, redact,
                                         sha=good, label="control", where=WHERE)
        if ran.pop("passed"):
            control["result"], result, note = "passed", "pass", ""
        elif not note:
            control["result"], result, note = "failed", ALSO_PRESENT, f"{ALSO_PRESENT} on {a.good} ({good[:12]})"
        control.update(ran)
    row = {"item": ITEM, "method": a.method, "result": result, "note": scrub(note), "cmd": scrub(a.cmd),
           "deployed": deployed, "control": control, "at": core.now()}
    _append(r, row)
    if diagnosis.at_gate(r.state()):  # the gate wrote the result file, and somebody may be reading it
        diagnosis.write_result(r)
    print(f"PROOF {ITEM} Reproduction {result} [{a.method}]{' · ' + row['note'] if note else ''}")
    for name, half in (("DEPLOYED", deployed), (f"CONTROL {a.good}", control)):
        if "log" in half:
            carried = f" with {', '.join(half['carried'])}" if half["carried"] else ""
            print(f"{name} {half['sha'][:12]} exit {half['exit']}{carried} → {half['log']}")
    if result == "pass":
        print(f"NEXT name the Culprit under `## Culprit`, from `{diff_command(row)}`")
    return 0


def _diff_citations(r, row: dict, claim: str) -> tuple[int, list[str]]:
    """(how many `path:line` in the claim are in a file the diff touches, those whose line is on neither side)."""
    sides = row["control"]["sha"], row["deployed"]["sha"]
    touched = core.git(r.main, "diff", "--name-only", "--no-renames", "-z", *sides).split("\0")
    found, bad = 0, []
    for m in core.CITATION.finditer(claim):
        rel, numbers = m.group(1) or m.group(3), m.group(2) or m.group(4)
        if rel not in touched:
            continue
        found += 1
        # Either side: the line that caused it may be one the diff took away.
        longest = max(len(core.git_run(r.main, "show", f"{sha}:{rel}", errors="replace").stdout.splitlines())
                      for sha in sides)
        if not all(1 <= int(n) <= longest for n in re.findall(r"\d+", numbers)):
            bad.append(f"{rel}:{numbers}")
    return found, bad


def culprit_problems(r, section: str) -> list[str]:
    """Once both halves were seen, `## Culprit` names the change, cited in the diff, or says it is not settled."""
    row, claims = latest(r), diagnosis.claims(section)
    named = [claim for claim in claims if not UNSETTLED.match(diagnosis.BULLET.sub("", claim))]
    if row.get("result") != "pass":  # no diff to cite
        return [problem for claim in named for problem in diagnosis.citation_problems(r, claim)]
    if not claims:
        return [f"## Culprit is empty: name the change in `{diff_command(row)}` that caused it, each claim with its "
                "path:line, or write `The diff did not settle it: <why>`"]
    out = []
    for claim in named:
        found, bad = _diff_citations(r, row, claim)
        short = claim if len(claim) <= 80 else claim[:77] + "..."
        if not found:
            out.append(f"claim \"{short}\" cites no path:line of a file in `{diff_command(row)}`")
        out += [f"claim \"{short}\": {cite} is on neither side of that diff" for cite in bad]
    return out


def _missing(r, text: str) -> tuple[list[str], bool]:
    """(the files the Culprit cites that the control ref does not have, whether those are all of them)."""
    row = latest(r)
    if "log" not in row.get("control", {}):  # the check never ran there
        return [], False
    here: dict[str, bool] = {}
    for claim in diagnosis.claims(core.sections(text).get("culprit", "")):
        if UNSETTLED.match(diagnosis.BULLET.sub("", claim)):
            continue
        for m in core.CITATION.finditer(claim):
            rel = m.group(1) or m.group(3)
            deployed, control = (core.git_run(r.main, "cat-file", "-e", f"{row[ref]['sha']}:{rel}").returncode == 0
                                 for ref in ("deployed", "control"))
            if deployed or control:  # else it is evidence, or no file at all
                here[rel] = control
    missing = [rel for rel, there in here.items() if not there]
    return missing, bool(missing) and len(missing) == len(here)


def _said(text: str) -> list[tuple[bool, str]]:
    """(applicable, why) for each `Control:` line of the Diagnosis."""
    found = map(CONTROL_LINE.match, text.splitlines())
    return [(not m.group(1), m.group(2).strip(" *_`")) for m in found if m]


def _proposal(r, missing: list[str]) -> str:
    control = latest(r)["control"]
    return f"{control['ref']} ({control['sha'][:12]}) does not have {', '.join(missing)}, which the Culprit names"


def not_applicable(r, text: str) -> str:
    """Why the control run compared nothing, or ''. Until the run has said which, a proposal stands: never "passed"."""
    missing, every = _missing(r, text)
    said = _said(text)
    denied = [why for applicable, why in said if not applicable]
    if not missing or not denied and (not every or any(why for _, why in said)):
        return ""
    return next(filter(None, denied), "") or _proposal(r, missing)


def applicable_problems(r, text: str) -> list[str]:
    """The harness proposes "not applicable" when the control ref has none of the Culprit's files; the run says why."""
    missing, every = _missing(r, text)
    said = _said(text)
    if len(said) > 1 or any(not why for _, why in said):
        return [f"the `Control:` line is there twice or gives no reason: {SAY}"]
    if said and not said[0][0] and not missing:
        return ["`Control: not applicable` needs a control ref the check ran on, and a file under ## Culprit, with its "
                "path:line, that this ref does not have"]
    return [f"{_proposal(r, missing)}, so nothing was compared there: {SAY}"] if every and not said else []


def disclosure_problems(r, handoff: str) -> list[str]:
    why = not_applicable(r, diagnosis.read(r)[0]) if diagnosis.investigates(r.state()) else ""
    if not why or re.search(r"(?i)\bcontrol\b[^\n]*\bnot[- ]applicable\b", handoff):
        return []
    return [f"the handoff must say it, on one line: The control is not applicable, nothing was compared: {why}"]


def left_behind(r) -> list[str]:
    """The check is written in ROOT, but a go may move ROOT to another base, and most Verdicts change nothing here."""
    s = r.state()
    if not latest(r) or s.gate in ("go", "stop") or not r.root.exists():
        return []
    left = [line[3:] for line in r.dirty()]
    return [f"ROOT has uncommitted changes ({', '.join(left)}): keep the check in {r.dir / 'evidence'} until the "
            "owner says go"] if left else []
