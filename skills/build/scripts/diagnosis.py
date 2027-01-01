"""Phase 0 of an investigate run: check the Diagnosis and record the owner's answer at the gate (ADR 0006)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import core
import escape
import hotfix
import reality

KIND = "investigate"
VERDICTS = ("fix", "not-code", "cannot-reproduce", "elsewhere")
ANSWERS = ("go", "redirect", "stop")
GATE_WAIT = "diagnosis"  # the reason of `harness wait <T> owner "diagnosis"`, which the run waits with at the gate
RESULT = "result.json"  # what another program reads of an investigate run, and all it reads (ADR 0008)
DRAFT = "draft-contract.md"  # an `elsewhere` run's contract for the other repo

# Lenient about markdown around the label, so a second, bolded verdict is still counted.
_LABEL = r"^[\s>#*_-]*{}[*_]*\s*:(.*)$"
VERDICT_LINE = re.compile(_LABEL.format("verdict"), re.IGNORECASE)
DEPLOYED_LINE = re.compile(_LABEL.format("deployed(?: sha)?"), re.IGNORECASE)
BASE_LINE = re.compile(_LABEL.format("base"), re.IGNORECASE)
CULPRIT_LINE = re.compile(_LABEL.format("culprit(?: pr)?"), re.IGNORECASE)
LAYER_LINE = re.compile(_LABEL.format("missed by"), re.IGNORECASE)
SHA = re.compile(r"^[0-9a-f]{7,40}$")
EVIDENCE_REF = re.compile(r"(?<![\w./-])((?:evidence/[\w.@+/-]*[\w@+-])|inputs\.md)(?::(\d+)(?:-(\d+))?)?")
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
DEPLOYED_QUESTION = "Which git ref is deployed to production? The Reproduction is proven against it."
# A test directory, or a file named like a test.
TEST_PATH = re.compile(r"(?:^|/)(?:tests?|__tests__|\w*Tests)/|^specs?/"
                       r"|(?:^|/)(?:test_[^/]*|[^/]*(?:[._-](?:test|spec)|Tests?)\.[^/.]+)$")
# The deployed run never got as far as the check.
NOT_LOADED = re.compile(r"ModuleNotFoundError|ImportError|Cannot find module|Failed to resolve import"
                        r"|ECONNREFUSED|Connection refused")
TABLE_RULE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
HEADING = re.compile(r"^\s*#{1,6}\s")


def builds(verdict: str, gate: str) -> bool:
    """Whether this Verdict, with the owner's answer, goes on to a build and a PR."""
    return verdict == "fix" or (verdict == "cannot-reproduce" and gate == "go")


def investigates(state: core.State) -> bool:
    return state.kind == KIND


def at_gate(state: core.State) -> bool:
    """Whether the run waits on the owner's go, redirect or stop."""
    return investigates(state) and (state.waiting, state.waiting_reason) == ("owner", GATE_WAIT)


def evidence_files(folder: Path, secret: list[str] = ()) -> list[str]:
    """What a folder of handed-over evidence holds, as paths in it. Refuses what may not go into a run folder."""
    if not folder.is_dir():
        raise core.Usage(f"--evidence {folder}: no such folder")
    found = []
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder).as_posix()
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise core.Usage(f"--evidence: {rel} is a link or no plain file; give a copy of what it names")
        if path.is_dir() or path.name == ".DS_Store":  # the Finder writes that one, not who hands it over
            continue
        if core.is_secret(rel, secret):
            raise core.Usage(f"--evidence: {rel} is named like a secret, which no run may read")
        found.append(rel)
    if not found:
        raise core.Usage(f"--evidence {folder}: there is no file in it")
    return found


def copy_evidence(source: Path, files: list[str], into: Path) -> None:
    for rel in files:
        (into / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / rel, into / rel)


def take_evidence(r, source: Path, files: list[str]) -> bytes:
    """Copy the evidence into the run, byte for byte. Gives what `inputs.md` says of it: every file by name, and the
    whole text of each `.md`, which is what somebody wrote and not a log."""
    copy_evidence(source, files, r.dir / "evidence")
    out = ("Evidence handed over at the start:\n" + "".join(f"- evidence/{rel}\n" for rel in files)).encode()
    for rel in files:
        if rel.lower().endswith(".md"):
            out += f"\n## evidence/{rel}\n\n".encode() + (source / rel).read_bytes() + b"\n"
    return out


def resolve_ref(r, ref: str) -> str:
    """The commit `ref` names, or ''. The remote's value wins, so a moved release tag is not read stale."""
    if ref.startswith("-") or ":" in ref or len(ref.split()) != 1:
        return ""
    fetched = core.git_run(r.main, "fetch", "--quiet", "--no-tags", r.config["repo"]["remote"], ref).returncode == 0
    p = core.git_run(r.main, "rev-parse", "--verify", "--quiet", f"{'FETCH_HEAD' if fetched else ref}^{{commit}}")
    return p.stdout.strip() if p.returncode == 0 else ""


def deployed_ref(r, flag: str) -> tuple[str, str, str]:
    """(sha, why there is none, the ref it was named by). `--deployed` wins over `[release] deployed_ref_cmd`."""
    if flag:
        sha = resolve_ref(r, flag)
        if not sha:
            raise core.Usage(f"--deployed {flag}: git does not know that ref")
        return sha, "", flag
    cmd = r.config["release"].get("deployed_ref_cmd", "").strip()
    if not cmd:
        return "", "no --deployed, and [release] deployed_ref_cmd is not set", ""
    # Only the ref is taken from the output, and nothing the command prints is shown.
    p = subprocess.run(cmd, shell=True, cwd=r.main, capture_output=True, text=True)
    if p.returncode != 0:
        return "", f"[release] deployed_ref_cmd exited {p.returncode}", ""
    lines = [line.strip() for line in p.stdout.splitlines() if line.strip()]
    sha = resolve_ref(r, lines[-1]) if lines else ""
    if not sha:
        return "", "[release] deployed_ref_cmd printed no ref git knows", ""
    return sha, "", lines[-1]


def set_deployed(r, flag: str) -> None:
    """Apply `--deployed` to a run that already exists."""
    s = r.state()
    sha, _, ref = deployed_ref(r, flag)
    old = s.deployed_sha
    if old == sha:
        r.set(deployed_ref=ref)  # [release] branch_template is filled from the name
        return
    if old and s.gate == "go":
        raise core.Usage(f"the owner said go on deployed {old[:12]}: the owner answers `redirect` first (`harness owner-token {r.key} redirect`)")
    r.set(deployed_sha=sha, deployed_ref=ref)
    r.journal("decided", f"deployed ref {flag} = {sha}")


def ask_deployed(r) -> str:
    """File the blocking question once; return what the run is waiting on."""
    asked = [q for q in core.parse_clarify(core.clarify_path(r)) if q.get("context") == DEPLOYED_QUESTION]
    qid = asked[-1]["id"] if asked else core.add_question(
        r, DEPLOYED_QUESTION, "a tag, branch or sha", blocking=True, stage="diagnosis")
    if core.by_autopilot(r):
        return (f"{qid}: {DEPLOYED_QUESTION} It waits on the owner: end the turn. Once they have answered, "
                f"`harness clarify {r.key} status` has their answer. Then `harness init {r.key} --deployed <ref>`")
    return (f"{qid} ({core.clarify_path(r)}): ask the owner, record the answer with `harness clarify`, "
            f"then `harness init {r.key} --deployed <ref>`")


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


def citation_problems(r, claim: str) -> list[str]:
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
    cites, missing = core.find_citations(r.root, rest)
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


def proposed_base(text: str) -> str:
    """The Diagnosis's `Base:` line; main when it has none, '' when it is unreadable."""
    bases = labelled(BASE_LINE, text) or ["main"]
    return bases[0] if len(bases) == 1 and bases[0] in hotfix.BASES else ""


def culprit(text: str) -> tuple[str, str, list[str]]:
    """(the PR a `Culprit:` line names or '', the layer that missed it, what is wrong with either line)."""
    import learn
    named, layers = labelled(CULPRIT_LINE, text), labelled(LAYER_LINE, text)
    problems = []
    pr = named[0] if named and named[0].lower() != "none" else ""
    if len(named) > 1 or (pr and not escape.PR_REF.match(pr)):
        problems.append("write at most one line `Culprit: <PR url, #number or none>`")
    layer = layers[0].lower() if layers else "unknown"
    if len(layers) > 1 or layer not in learn.LAYERS:
        problems.append(f"write at most one line `Missed by: <{' | '.join(learn.LAYERS)}>`")
    return ("", "unknown", problems) if problems else (pr, layer, [])


def contract_problems(r, needed_by: str = "Verdict fix", base: str = "") -> list[str]:
    path = r.dir / "contract.md"
    if not path.exists():
        return [f"{needed_by} needs the ticket contract at {path}"]
    text = path.read_text()
    n = len(core.parse_contract(text)["acceptance"])
    out = [] if 2 <= n <= 6 else [core.count_problem("contract.md", n)]
    s = r.state()
    if not s.no_reality_check:
        # The contract has to be true on the tree the fix is built from.
        ref = hotfix.start_sha(s, base or proposed_base(read(r)[0]))
        out += reality.reality_problems(text, r.main, ref=ref)
    return out


def problems(r) -> list[str]:
    import control_ref  # it reads this module
    import ladder  # so does this one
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
    if r.state().probe_cap and verdict != "cannot-reproduce":
        out.append("the probe cap ended phase 0: the Verdict is cannot-reproduce until the owner says redirect")
    if verdict != "not-code" and not sha:
        out.append("needs one line `Deployed: <sha>`, the 7-40 hex characters of the deployed commit")
    resolved = r.state().deployed_sha
    if verdict != "not-code" and not resolved:
        out.append(f"the deployed ref is not resolved: `harness init {r.key} --deployed <ref>`")
    elif sha and resolved and not resolved.startswith(sha):
        out.append(f"`Deployed: {sha}` is not the run's deployed commit {resolved[:12]}")
    if not proposed_base(text):
        out.append(f"write at most one line `Base: <{' | '.join(hotfix.BASES)}>`")
    out += culprit(text)[2]
    sections = core.sections(text)
    needed = ["evidence"] if verdict == "cannot-reproduce" else ["cause", "evidence"]
    for name in ("cause", "evidence"):
        found = claims(sections.get(name, ""))
        if name in needed and not found:
            out.append(f"## {name.title()} is empty")
        for claim in found:
            out += citation_problems(r, claim)
    out += control_ref.culprit_problems(r, sections.get("culprit", "")) + control_ref.left_behind(r)
    out += control_ref.applicable_problems(r, text)
    out += ladder.problems(r, text)
    if verdict == "fix":
        if not sections.get("reproduction", "").strip():
            out.append("## Reproduction is empty: say which check fails because of the Incident")
        out += contract_problems(r)
    return out


def result(r) -> dict:
    """What `result.json` says, from the Diagnosis and its Proofs as they are now. The keys never change:
    `control_reason` is there only beside a control that is not applicable."""
    import control_ref  # it reads this module
    import ladder  # so does this one
    text, verdict, _ = read(r)
    parts = core.sections(text)

    def told(name: str) -> list[str]:
        return [BULLET.sub("", claim) for claim in claims(parts.get(name, ""))]

    named, proven, tried = culprit(text)[0], reproductions(r)[1], control_ref.latest(r)
    # Before a fix there is no Proof on this build, and the control ref says whether the check shows the Incident.
    proven = proven or ([tried] if tried else [])
    seen = core.adapter(r).recorded_crash(r)
    uncompared = control_ref.not_applicable(r, text)
    present = tried["note"] if tried.get("result") == control_ref.ALSO_PRESENT and not uncompared else ""
    return {"verdict": verdict,
            "reproduction": "proven" if proven and all(p["result"] == "pass" for p in proven) else "not-verified",
            "control": control_ref.NOT_APPLICABLE if uncompared else tried["control"]["result"] if tried else "not-run",
            **({"control_reason": uncompared} if uncompared else {}),
            "suspect": "\n".join([*told("cause"), *(f"Culprit: {claim}" for claim in told("culprit")),
                                  *([f"Culprit: {named}"] if named else [])]),
            "tried": [*ladder.tried(r), *told("tried"), *([seen["said"]] if seen else [])],
            "evidence": [str(p) for p in sorted((r.dir / "evidence").rglob("*")) if p.is_file() and p.name != ".DS_Store"],
            "notes": "\n".join(filter(None, [parts.get("notes", "").strip(), present]))}


def write_result(r) -> None:
    path = r.dir / RESULT
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result(r), indent=2) + "\n")
    os.replace(tmp, path)


def saved_result(r) -> dict:
    """`result.json` as it was last written. Empty when there is none that can be read."""
    try:
        found = json.loads((r.dir / RESULT).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def fingerprint(r) -> str:
    """What the cold read covered: the Diagnosis and the contract written from it."""
    digest = hashlib.sha256()
    for name in ("diagnosis.md", "contract.md"):
        path = r.dir / name
        body = path.read_bytes() if path.exists() else b""
        digest.update(f"{name}:{len(body)}:".encode() + body)
    return digest.hexdigest()


def cold_read_problems(r) -> list[str]:
    reads = [rv for rv in core.load_reviews(r) if rv["kind"] == "diagnosis"]
    if not reads:
        return ["no plan-reviewer review of the Diagnosis is recorded (a review of kind `diagnosis`)"]
    out = [f"{f['id']} {f['severity']} open: {f.get('summary', '')}" for rv in reads for f in rv["findings"]
           if f["status"] == "open" and f["severity"] in ("P1", "P2")]
    if reads[-1].get("diagnosis") != fingerprint(r):
        out.append("diagnosis.md or contract.md changed after the plan-reviewer read it: dispatch it again")
    return out


def build_problems(r) -> list[str]:
    """Why an investigate run may not build yet. Empty for every other run."""
    s = r.state()
    if not investigates(s):
        return []
    if s.gate != "go":
        return [f"diagnosis gate: the owner has not said go (`harness owner-token {r.key} go \"<their words>\"`, "
                f"then `harness owner {r.key} go`)"]
    if not builds(s.verdict, "go"):
        return [f"diagnosis gate: Verdict {s.verdict} ends without a build"]
    return []


def ending(r) -> str:
    """The Verdict that ends this run without a PR, or '' while it builds."""
    s = r.state()
    if not investigates(s):
        return ""
    verdict = s.verdict if s.gate else read(r)[1]
    return "" if builds(verdict, s.gate) else verdict


def answer_problems(r) -> list[str]:
    """For a run ending without a PR: a checked Diagnosis, and the owner's answer to that very text."""
    s = r.state()
    out = problems(r)
    if s.gate not in ("go", "stop"):
        out.append(f"diagnosis gate: the owner has not answered go or stop "
                   f"(`harness owner-token {r.key} go|stop \"<their words>\"`, then `harness owner {r.key} go|stop`)")
    elif (r.dir / "diagnosis.md").exists() and s.gate_read != fingerprint(r):
        out.append("diagnosis.md or contract.md changed after the owner answered: pass the gate again")
    return out


def unchanged_problems(r) -> list[str]:
    """A run ending without a PR leaves this repo as it found it."""
    s = r.state()
    out = []
    if r.root.exists() and r.head() != s.must(core.State.base_sha):
        out.append("this Verdict means no change in this repo, but the run's branch has commits")
    if s.pr:
        out.append(f"this Verdict means no change in this repo, but the run has a PR: {s.pr}")
    return out


def ending_handoff_problems(r, verdict: str) -> list[str]:
    path = r.dir / "handoff.md"
    if not path.exists():
        return []  # the handoff shape check says so
    text = path.read_text()
    sections = core.sections(text)
    if verdict == "not-code":
        if sections.get("needs you", "").strip() in core.NOTHING_LINES:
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
        n = len(core.parse_contract(body)["acceptance"])
        return out if 2 <= n <= 6 else out + [core.count_problem(DRAFT, n)]
    return []


def check_reproduction_args(r, a, method: str) -> None:
    """Refuse a `prove --reproduction` that cannot run as asked."""
    if not investigates(r.state()):
        raise core.Usage(f"{r.key} is not an investigate run: only an Incident has a Reproduction")
    refused = build_problems(r)
    if not r.state().deployed_sha:
        refused.append(f"no deployed ref: `harness init {r.key} --deployed <ref>`")
    if refused:
        raise core.Fail("; ".join(refused))
    if not by_recording(a, method):
        check_command(a, method, "the deployed ref")


def by_recording(a, method: str) -> bool:
    """Whether this Reproduction rests on a recorded crash: a `sim` item has no command to run on two trees."""
    return method == "sim" and a.result == "pass" and not a.cmd and not a.forward_port


def recorded_on_deployed(r) -> dict:
    """The half of a `sim` Reproduction on the deployed ref, from the script that checked the recording."""
    seen = core.adapter(r).recorded_crash(r)
    if not seen:
        raise core.Fail("a [sim] Reproduction needs a recording of the crash that a script has checked "
                        f"(iOS: `harness ios record start|stop|check {r.key}`)")
    if seen["why"]:
        raise core.Fail(f"the recording does not show the Incident: {seen['why']}")
    return {"sha": seen["sha"], "log": seen["log"], "recording": seen["recording"], "carried": []}


def check_command(a, method: str, where: str) -> None:
    """Refuse a Reproduction whose command cannot run on two trees. `where`: the older one."""
    if a.companion:
        raise core.Usage("--reproduction and --companion are different proofs; pass one")
    if not a.cmd:
        if a.result != "not-verified":
            raise core.Usage("a Reproduction is proven by running it: --cmd, or --result not-verified with --note")
        return
    if method not in core.CMD_METHODS:
        raise core.Usage(f"--reproduction --cmd needs a unit, e2e or api item, not [{method}]")
    for placeholder in ("{port}", "{inspector}"):
        if placeholder in a.cmd:
            raise core.Usage(f"{placeholder} reaches the server of the run's tree, not {where}: "
                          "the command must start what it tests under {root}")


def carry_tests(r, into, tree=None, since: str = "") -> list[str]:
    """Copy the test files `tree` added or changed since `since`, so an older tree can run the Reproduction."""
    tree, since = tree or r.root, since or r.state().must(core.State.base_sha)
    listed = (core.git(tree, "diff", "--name-only", "--no-renames", "--diff-filter=d", "-z", since)
              + "\0" + core.git(tree, "ls-files", "-o", "--exclude-standard", "-z"))
    carried = []
    for rel in sorted(set(listed.split("\0"))):
        source = tree / rel
        if (rel and TEST_PATH.search(rel) and source.is_file()
                and not core.is_secret(rel, r.config["secrets"]["patterns"])):
            (into / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, into / rel)
            carried.append(rel)
    return carried


def run_on_deployed(r, a, log, regex: str, ad, step: str, redact) -> tuple[dict, str]:
    """Run the Reproduction on the deployed ref. Returns (what ran, why it showed no failure or '')."""
    ran, why = run_on_ref(r, a.cmd, log, regex, ad, step, redact, sha=r.state().must(core.State.deployed_sha),
                          label="deployed", where="the deployed ref")
    ran.pop("passed")
    return ran, why


def run_on_ref(r, cmd: str, log, regex: str, ad, step: str, redact, *, sha: str, label: str, where: str,
               tests_from=None, times: int = 1) -> tuple[dict, str]:
    """Run the Reproduction on a scratch worktree of `sha`, where it should fail.

    The tests come from the run's worktree, or from `tests_from` as they differ from `sha`. `passed` in
    what ran means the command ran properly there and showed no failure. With `times`, it runs again until it
    does not pass, that often at most; `runs` is then how often it ran, and the log is the last run's.
    """
    notes: list[str] = []
    with core.worktree_at(r, sha, label, notes) as root:
        carried = carry_tests(r, root, tests_from, sha if tests_from else "")
        for runs in range(1, times + 1):
            res = core.run_command(core._expand_at(cmd, r, root), root, log, regex, ad.count_tests, redact=redact)
            if res["exit"]:
                break
    ran = {"sha": sha, "exit": res["raw_exit"], "log": str(log), "carried": carried, **({"runs": runs} if times > 1 else {})}
    short = sha[:12]
    output = log.read_text()
    klass = core.classify_failure(ad, step, output, r) if res["raw_exit"] else ""
    why, passed = "", False
    if any(n.startswith("WARN setup failed") for n in notes):
        why = f"setup failed on {where} {short}, so its failure says nothing"
    elif res.get("tests_ran") == 0:
        why = f"0 tests ran on {where} {short}"
    elif res["raw_exit"] == 0:
        why, passed = f"the command passes on {where} {short}: no failure was seen", True
    elif res.get("did_not_run") or res["raw_exit"] < 0:
        why = f"the command could not run on {where} {short} (exit {res['raw_exit']})"
    elif klass in ("BUILD_FAIL", "ENV_BLOCKED", "ENV_FLAKY", "UNVERIFIABLE"):
        why = f"the run on {where} {short} is {klass}, not a failure of the check"
    elif NOT_LOADED.search(output):
        why = f"the check could not load or reach what it tests on {where} {short}"
    return {**ran, "passed": passed}, why


def reproductions(r) -> tuple[bool, list[dict]]:
    """Whether one was ever recorded against this deployed ref, and each item's latest on this build."""
    sha = r.state().deployed_sha
    ever = [p for p in core.proofs(r) if p.get("reproduction") and p.get("deployed", {}).get("sha", sha) == sha]
    if not ever:
        return False, []
    build = r.build_fingerprint()
    return True, list({p["item"]: p for p in ever if p["build"] == build}.values())


def never_seen(r, ever: bool) -> bool:
    """Go on cannot-reproduce stands as not-verified until someone tries to prove it."""
    return not ever and r.state().reproduction == "not-verified"


def reproduction_problems(r) -> list[str]:
    """A fix is done when the Reproduction is proven here, or recorded not-verified."""
    ever, rows = reproductions(r)
    if rows:
        return [f"{p['item']}: the Reproduction fails on this build ({p['note']})" for p in rows
                if p["result"] == "fail"]
    if never_seen(r, ever):
        return []
    return [f"no Reproduction proof on build {r.build_fingerprint()[:12]}: "
            f"`harness prove {r.key} A1 --method <m> --reproduction --cmd \"<the check>\"`"]


def disclosure_problems(r, handoff: str) -> list[str]:
    """A fix built on a Reproduction nobody saw fail has to say so."""
    if not investigates(r.state()):
        return []
    ever, rows = reproductions(r)
    if not (never_seen(r, ever) or any(p["result"] == "not-verified" for p in rows)):
        return []
    if re.search(r"(?im)reproduction\b[^.;\n]*\bnot[- ]verified", handoff):
        return []
    return ["the handoff must disclose it, on one line: the Reproduction is not-verified"]


def answerable(r, kind: str) -> None:
    """Refuse an answer to a gate this run does not have."""
    s = r.state()
    if not investigates(s):
        raise core.Usage(f"{r.key} is not an investigate run: `{kind}` answers a diagnosis gate")
    if s.status in core.FINISHED_STATUSES:
        raise core.Usage(f"{r.key} is {s.status}; report a problem with `harness owner {r.key} fix`")


def ends_wait(state: core.State, mark: str) -> bool:
    """Whether a go or redirect ends what the run waits on: the gate's own wait, or the one with this mark, which was
    open when the owner's token was made. Never a run cap: only `wait clear` lets a run go on past it."""
    import owner_token  # it reads this module
    if at_gate(state):
        return True
    return owner_token.wait_mark(state) == mark and not state.waiting_reason.startswith(core.RUN_CAP)


def check_unchanged(r, kind: str, then: core.State, seen: str) -> None:
    """Refuse an answer when the owner gave another one while it was applied, and a go when what it was checked against
    has changed."""
    import owner_token  # it reads this module
    now = r.state()
    if (now.gate, now.gate_read) != (then.gate, then.gate_read):
        raise owner_token.Closed(f"too late, so nothing was recorded: the owner has answered the gate since, with {now.gate}")
    if kind == "go" and (
            fingerprint(r) != seen or cold_read_problems(r)
            or (now.deployed_sha, now.probe_cap) != (then.deployed_sha, then.probe_cap)):
        raise core.Fail("diagnosis gate: the Diagnosis, the contract, their review, the deployed ref or the probe cap changed "
                        "while the go was applied, so the go was not recorded: look again")


def answer(r, kind: str, said: dict) -> str:
    """Apply the owner's answer at the gate. `go` is refused until the Diagnosis is checked and read cold.

    `said` is what the owner's token says. Its `base` overrides the Diagnosis's proposal. Returns what the run is now
    blocked on, or ''. A question the answer was not for stays open, and refuses nothing.
    """
    import control_ref  # it reads this module
    import ladder  # so does this one
    answerable(r, kind)
    s, words, base = r.state(), said["words"], said.get("base", "")
    seen = said.get("read") or fingerprint(r)  # before the text is read, so a later change of it shows
    if kind == "go":
        refused = problems(r) + cold_read_problems(r)
        if read(r)[1] == "cannot-reproduce":
            refused += contract_problems(r, "go on cannot-reproduce")
        if refused:
            raise core.Fail("diagnosis gate: " + "; ".join(refused))
    text, verdict, _ = read(r)
    approved = kind == "go" and builds(verdict, kind)
    if base and not approved:
        raise core.Usage("--base goes with a `go` that builds")
    moved = ""
    if approved:
        chosen = base or proposed_base(text)
        if chosen != proposed_base(text):
            wrong = contract_problems(r, base=chosen)
            if wrong:
                raise core.Fail("diagnosis gate: " + "; ".join(wrong))
        hotfix.move(r, chosen)  # refuses before anything is recorded
        moved = f", base {chosen}"
    values = {"gate": kind, "verdict": verdict, "gate_read": seen,
              "reproduction": "not-verified" if approved and verdict == "cannot-reproduce" else "",
              "closed_verdict": "",
              "contract": str(r.dir / "contract.md") if approved else ""}
    if kind == "redirect":  # back to phase 0, with a fresh Probe budget
        values.update(probe_calls="", probe_tokens="", probe_cap="", forward_port_choice="")
    with r.hold():  # git is done, so nothing below is slow
        answerable(r, kind)
        check_unchanged(r, kind, s, seen)
        now = r.state()
        if kind == "stop":  # a run that ended has no use for an open question
            values.update(status="stopped", waiting="", waiting_reason="", waiting_since="", waiting_cap=[])
        else:
            if now.status == "stopped":
                values["status"] = "intake"
            if ends_wait(now, said.get("question", "")):
                values.update(core.wait_ended(now))
        r.set(**values)
        if kind != "stop":
            core.ask_next(r)
    if kind == "redirect":  # that Diagnosis was sent back, so it is no result
        control_ref.forget(r)
        ladder.forget(r)
        (r.dir / RESULT).unlink(missing_ok=True)
    else:
        write_result(r)
    r.journal("decided", f"diagnosis gate: owner {kind} (Verdict {verdict or '-'}{moved}): {words}")
    named, layer, _ = culprit(text)
    if kind == "go" and named:  # only a Diagnosis the owner accepted puts a fault on another run
        escape.record(r, named, layer)
    return hotfix.settle(r) if approved and hotfix.is_hotfix(r.state()) else ""


def cmd_diagnosis(a) -> int:
    r = core.Run(a.key).require()
    if not investigates(r.state()):
        raise core.Usage(f"{r.key} is not an investigate run (`harness init {r.key} --investigate`)")
    found = problems(r)
    verdict = read(r)[1]
    waiting = ""
    if verdict and verdict != "not-code" and not r.state().deployed_sha:
        waiting = ask_deployed(r)
    if found:
        print("DIAGNOSIS INVALID:\n" + "\n".join(f"  - {p}" for p in found))
        if waiting:
            print(f"BLOCKED by {waiting}")
        return 3 if waiting else 1
    cap = r.state().probe_cap
    print(f"DIAGNOSIS OK · Verdict {verdict}" + (f" · probe cap hit: {cap}" if cap else ""))
    return 0


def register(sub) -> None:
    s = sub.add_parser("diagnosis", help="check an investigate run's diagnosis.md and its contract")
    s.add_argument("key")
    s.add_argument("action", choices=["check"])
    s.set_defaults(fn=cmd_diagnosis)
