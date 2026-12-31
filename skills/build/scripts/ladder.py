"""More ways to reproduce an Incident in phase 0, and a bisect for its Culprit (bug-reproduction 04).

`harness try <T> <rung> …` makes one try on the deployed ref and records it. The rungs go in order: steps, conditions,
sanitizers, then test-only code and a repeat loop. The first three count against the Probe cap. The last two, and
`harness bisect <T>`, wait on the owner with their cost named, and run once on their yes. The ladder stops at the first
try that shows a failure. Every row is in `verify/tries.jsonl`, and `result.json` lists them under `tried`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import control_ref
import core
import diagnosis
import owner_token
import probes

RUNGS = ("steps", "conditions", "sanitizers", "test-only-code", "repeat")
CAPPED = RUNGS[:3]  # these count against the Probe cap; the others wait on the owner
SET_ASIDE, BISECT = "set-aside", "bisect"
ASKED = {"test-only-code": "test-only code", "repeat": "a repeat loop", BISECT: "a bisect"}  # what the owner is asked for
REPRODUCED, NOT_REPRODUCED, COULD_NOT_RUN, SKIPPED = "reproduced", "not reproduced", "could not run", "skipped"
FOUND, RANGE_LEFT, OLDER = "found", "range left", "older"
TEST_ONLY = re.compile(r"(?i)\btest-only code\b")
HOW = '--cmd "<the check>", --recorded (a recording that a script checked) or --skip "<why it does not apply>"'


# ---------------------------------------------------------------- the rows

def _path(r) -> Path:
    return r.dir / "verify" / "tries.jsonl"


def _append(r, row: dict) -> None:
    with _path(r).open("a") as f:
        f.write(json.dumps({**row, "on": r.state().deployed_sha, "at": core.now()}) + "\n")
    if diagnosis.at_gate(r.state()):  # the gate wrote the result file, and somebody may be reading it
        diagnosis.write_result(r)


def rows(r) -> list[dict]:
    """What was tried on this deployed ref since the last redirect."""
    path, found = _path(r), []
    for line in path.read_text().splitlines() if path.exists() else []:
        row = json.loads(line)
        found = [] if "redirected" in row else [*found, row]
    sha = r.state().deployed_sha
    return [row for row in found if row["on"] == sha]


def forget(r) -> None:
    """A redirect sent that Diagnosis back, so the ladder starts again. The rows and logs stay."""
    if _path(r).exists():
        _append(r, {"redirected": True})


def reproduced(found: list[dict]) -> dict:
    """The try the ladder stopped at: the last one that showed a failure and was not set aside. {} while it goes on."""
    hit: dict = {}
    for row in found:
        if row.get("result") == REPRODUCED:
            hit = row
        elif "set_aside" in row:
            hit = {}
    return hit


def tried(r) -> list[str]:
    """One line for each row, for `result.json`."""
    out = []
    for row in rows(r):
        yes = " (the owner allowed it)" if row.get("asked") else ""
        if "set_aside" in row:
            out.append(f"set aside: {row['set_aside']}")
        elif row.get("rung") == BISECT:
            out.append(f"bisect: {row['note']}{yes}")
        elif row.get("result") == SKIPPED:
            out.append(f"{row['rung']}: skipped ({row['note']})")
        elif "rung" in row:
            out.append(f"{row['rung']}: {row['what']}: {_outcome(row)}{yes}")
    return out


def _outcome(row: dict) -> str:
    return row["result"] + (f" {row['runs']}" if row.get("runs") else "") + (f" ({row['note']})" if row["note"] else "")


def problems(r, text: str) -> list[str]:
    """A Diagnosis made with test-only code says so."""
    hit = reproduced(rows(r))
    if hit.get("rung") != "test-only-code" or TEST_ONLY.search(text):
        return []
    return [f"the Incident was reproduced with test-only code ({hit['what']}): say so under ## Reproduction, in the "
            "words `test-only code`"]


# ---------------------------------------------------------------- the owner's yes

def question(name: str, cost: str) -> str:
    return f"allow {ASKED[name]}? {cost}"


def allowed(found: list[dict], reason: str) -> bool:
    """Whether the owner said yes to exactly this, and nothing has run on that yes."""
    return sum(row.get("allowed") == reason for row in found) > sum(row.get("asked") == reason for row in found)


def asks(reason: str) -> bool:
    """Whether a wait with this reason asks the owner for a costly step."""
    return any(reason.startswith(question(name, "")) for name in ASKED)


def allow(r, was: core.State, words: str) -> None:
    """The owner's token ended this wait. When the wait asked for a costly step, that was their yes to it."""
    if was.waiting == "owner" and asks(was.waiting_reason):
        _append(r, {"allowed": was.waiting_reason, "words": words})


def ask(r, reason: str) -> int:
    with r.hold():
        s = r.state()
        again = (s.waiting, s.waiting_reason) == ("owner", reason)  # the same question keeps its mark
        if not again:
            r.set(waiting="owner", waiting_reason=reason, waiting_since=core.now())
    if not again:
        r.journal("blocked", f"waiting on owner: {reason}")
    print(f"WAITING-OWNER {r.key} {reason}\n"
          f"Their yes is `{owner_token.command(r.key, owner_token.CLEAR)}` from their own terminal. Then run "
          f"`harness wait {r.key} clear`, and this command again. Their no is a redirect or a stop.")
    return 3


def _phase0(r, what: str) -> core.State:
    s = r.state()
    if not probes.in_phase0(s) or s.status not in core.ACTIVE_STATUSES:
        raise core.Fail(f"{what} belongs to phase 0 of an active investigate run; {r.key} is not in it")
    if not s.deployed_sha:
        raise core.Fail(f"no deployed ref: `harness init {r.key} --deployed <ref>`")
    return s


# ---------------------------------------------------------------- a try

def check_args(a, rung: str, what: str) -> None:
    alone = not (a.cmd or a.recorded or a.times is not None)
    if rung == SET_ASIDE:
        if not what or a.skip or not alone:
            raise core.Usage(f'say why, and nothing else: harness try <T> {SET_ASIDE} "<why that failure is not the Incident>"')
        return
    if a.skip:
        if what or not alone:
            raise core.Usage(f'--skip goes alone: harness try <T> {rung} --skip "<why it does not apply>"')
        return
    if a.cmd and a.recorded:
        raise core.Usage("--cmd and --recorded are two ways to decide a try: pass one")
    if not (a.cmd or a.recorded):
        raise core.Usage(f"say how it is tried: {HOW}")
    if not what:
        raise core.Usage(f'say what is tried: harness try <T> {rung} "<what>" …')
    if (rung == "repeat") != (a.times is not None) or (a.times is not None and (a.times < 2 or not a.cmd)):
        raise core.Usage("--times <n> goes with the repeat rung and no other: a repeat loop runs --cmd 2 times or more")
    if a.cmd:
        diagnosis.check_command(SimpleNamespace(companion=False, cmd=a.cmd, result=None), a.method, "the deployed ref")


def recording(r, found: list[dict]) -> dict:
    """What the last recording check said, for a try that no command can make. One recording is one try."""
    seen = core.adapter(r).recorded_crash(r)
    if not seen:
        raise core.Fail(f"no recording was checked. On iOS: `harness ios record start|stop|check {r.key}`. "
                        "Any other try is decided by --cmd")
    if any(row.get("deployed", {}).get("recording") == seen["recording"] for row in found):
        raise core.Fail(f"{Path(seen['recording']).stem} was counted as a try already: record this one")
    return seen


def cost(a, rung: str, what: str) -> str:
    if rung == "repeat":
        return f"that is up to {a.times} runs of the check on the deployed ref: {what}"
    return f"{what}. The Diagnosis would then rest on code that is not in the release"


def attempt(r, a, rung: str, what: str) -> int:
    s, found = _phase0(r, "a try"), rows(r)
    hit = reproduced(found)
    if rung == SET_ASIDE:
        if not hit:
            raise core.Fail("nothing was reproduced that could be set aside")
        _append(r, {"set_aside": what})
        r.journal("decided", f"try {hit['rung']} {hit['what']!r} set aside: {what}")
        print(f"SET ASIDE {hit['rung']} · {hit['what']}: the ladder goes on")
        return 0
    if s.probe_cap and probes.over_cap(r, f"try {rung}"):
        return 3
    below = [name for name in RUNGS[:RUNGS.index(rung)] if not any(row.get("rung") == name for row in found)]
    if below:
        raise core.Fail(f"the rungs go in order ({', '.join(RUNGS)}), and {below[0]} was not tried: try it, or "
                        f"`harness try {r.key} {below[0]} --skip \"<why it does not apply>\"`")
    if hit:
        raise core.Fail(f"{hit['rung']} reproduced it ({hit['what']} → {hit['deployed']['log']}), and the ladder stops "
                        f"at the first Reproduction. Prove it: `harness prove {r.key} A1 --method <m> --reproduction "
                        f"[--good <ref>] --cmd \"<the check>\"`. When that failure is not the Incident: "
                        f"`harness try {r.key} {SET_ASIDE} \"<why>\"`")
    if a.skip:
        _append(r, {"rung": rung, "result": SKIPPED, "note": owner_token.squash(a.skip)})
        print(f"TRY {rung} {SKIPPED} · {owner_token.squash(a.skip)}")
        return 0
    seen = recording(r, found) if a.recorded else {}  # refused before anything is counted or asked
    reason, spent = "", ""
    if rung in CAPPED:
        if probes.over_cap(r, f"try {rung} {what!r}"):
            return 3
        r.set(probe_calls=s.probe_calls + 1)  # counted before it runs, so an interrupted try is not free
    else:
        reason = question(rung, cost(a, rung, what))
        if not allowed(found, reason):
            return ask(r, reason)
    row = {"rung": rung, "what": what, **({"asked": reason} if reason else {}), **run(r, a, rung, seen)}
    if rung in CAPPED:
        spent = probes.spend(r, Path(row["deployed"]["log"]).read_text(errors="replace"), "probes and tries")
    _append(r, row)
    said = f"{rung} {_outcome(row)}"
    r.journal("found" if row["result"] == REPRODUCED else "decided", f"try {said}: {what}")
    print(f"TRY {said} · {what} → {row['deployed']['log']}" + (f"\n{spent}" if spent else ""))
    if row["result"] == REPRODUCED:
        print(f"NEXT that is the first Reproduction, so the ladder stops. Read the log. When the failure is the Incident, "
              f"prove it with `harness prove {r.key} A1 … --reproduction`; when it is not, "
              f"`harness try {r.key} {SET_ASIDE} \"<why>\"`")
    return 1 if row["result"] == COULD_NOT_RUN else 0


def run(r, a, rung: str, seen: dict) -> dict:
    """Make the try on the deployed ref: what the row says of it."""
    if seen:
        return {"result": NOT_REPRODUCED if seen["why"] else REPRODUCED, "note": seen["why"],
                "deployed": {"sha": seen["sha"], "log": seen["log"], "recording": seen["recording"]}}
    ad = core.adapter(r)
    redact = core.adapter_redact(ad, r)
    scrub = redact or (lambda text: text)
    regex = r.config["commands"].get("tests_ran_regex", "") if a.method in ("unit", "e2e") else ""
    logs = r.dir / "verify"
    log = logs / f"try-{len(list(logs.glob('try-*.log'))) + 1}-{rung}.log"
    times = a.times or 1
    ran, why = diagnosis.run_on_ref(r, a.cmd, log, regex, ad, core.METHOD_STEP[a.method], redact,
                                    sha=r.state().deployed_sha, label="try", where="the deployed ref", times=times)
    runs = ran.pop("runs", 1)
    if ran.pop("passed"):
        result, why, runs = NOT_REPRODUCED, "", f"in {runs} runs"
    else:
        result, runs = (COULD_NOT_RUN if why else REPRODUCED), f"on run {runs} of {times}"
    return {"result": result, "note": scrub(why), "method": a.method, "cmd": scrub(a.cmd), "deployed": ran,
            **({"runs": runs} if a.times else {})}


def cmd_try(a) -> int:
    r = core.Run(a.key).require()
    what = owner_token.squash(a.what)
    check_args(a, a.rung, what)
    with probes.one_at_a_time(r):
        return attempt(r, a, a.rung, what)


# ---------------------------------------------------------------- the bisect

def _builds(n: int) -> str:
    return f"{n} build{'' if n == 1 else 's'}"


def _short(shas: list[str]) -> str:
    return " ".join(sha[:12] for sha in shas)


def _left(r, bad: str, goods: list[str]) -> int:
    """How many commits can still be the first bad one."""
    return int(core.git(r.main, "rev-list", "--count", bad, "--not", *goods))


def cmd_bisect(a) -> int:
    r = core.Run(a.key).require()
    s = _phase0(r, "a bisect")
    if s.probe_cap and probes.over_cap(r, "bisect"):
        return 3
    proof = control_ref.latest(r)
    if proof.get("result") != "pass":
        raise core.Fail("a bisect needs a check that fails on the deployed ref and passes on a control ref: "
                        f"`harness prove {r.key} A1 --method <m> --reproduction --good <ref> --cmd \"<the check>\"` first")
    cap = int(r.config["investigate"]["bisect_builds"])
    if cap < 1:
        raise core.Fail("[investigate] bisect_builds is 0: this repo allows no bisect")
    found, control = rows(r), proof["control"]["sha"]
    goods, bad, first = [control], proof["deployed"]["sha"], []
    before = [row for row in found if row.get("rung") == BISECT and row["control"] == control]
    if before and before[-1]["result"] == RANGE_LEFT:  # go on where the last one stopped
        goods, bad = before[-1]["goods"], before[-1]["bad"]
    else:
        base = core.git(r.main, "merge-base", control, bad)
        first = [base] if base != control else []  # the control ref is on another branch: try where it left this one
    reason = ""
    if first or _left(r, bad, goods) > 1:
        reason = question(BISECT, f"that is up to {_builds(cap)} of the check, over the {_left(r, bad, goods)} commits "
                                  f"between {_short(goods)} and {bad[:12]}")
        if not allowed(found, reason):
            return ask(r, reason)
    row = bisect(r, proof, cap, goods, bad, first)
    _append(r, {"rung": BISECT, "control": control, **({"asked": reason} if reason else {}), **row})
    r.journal("found", f"bisect: {row['note']}")
    if row["result"] == FOUND:
        subject = core.git(r.main, "log", "-1", "--format=%s", row["bad"])
        print(f"BISECT {row['note']}: {subject}\n"
              f"NEXT name it under `## Culprit` of the Diagnosis, from `git show {row['bad'][:12]}`")
    else:
        print(f"BISECT {row['note']}")
        if row["result"] == RANGE_LEFT:
            print(f"The range left: `git log --oneline {row['bad'][:12]} --not {_short(row['goods'])}`")
    return 0


def bisect(r, proof: dict, cap: int, goods: list[str], bad: str, first: list[str]) -> dict:
    """Build commits between the two ends until one is the first bad one, or `cap` builds are used."""
    method = proof["method"].split(":")[0]
    ad = core.adapter(r)
    redact = core.adapter_redact(ad, r)
    regex = r.config["commands"].get("tests_ran_regex", "") if method in ("unit", "e2e") else ""
    steps: list[dict] = []
    result = stopped = ""

    def build(sha: str) -> str:
        ran, why = diagnosis.run_on_ref(
            r, proof["cmd"], r.dir / "verify" / f"{control_ref.ITEM}-bisect-{sha[:12]}.log", regex, ad,
            core.METHOD_STEP[method], redact, sha=sha, label="bisect", where="the bisected commit")
        outcome = "passes" if ran["passed"] else COULD_NOT_RUN if why else "fails"
        steps.append({"sha": sha, "result": outcome})
        return f"stopped, because the check could not run on {sha[:12]} ({why})" if outcome == COULD_NOT_RUN else outcome

    for sha in first:
        outcome = build(sha)
        if outcome == "fails":
            ref = proof["control"]["ref"]
            return {"result": OLDER, "steps": steps, "goods": goods, "bad": bad, "left": _left(r, bad, goods),
                    "note": f"stopped: the check already fails on {sha[:12]}, where {ref} left the history of the "
                            f"deployed ref. The bug is older than the diff of the two refs, and {ref} passes because of "
                            "a change on its own side"}
        stopped = "" if outcome == "passes" else outcome
    while not (result or stopped):
        if _left(r, bad, goods) <= 1:
            result = FOUND
        elif len(steps) >= cap:
            stopped = f"stopped at {_builds(cap)}"
        else:
            sha = core.git(r.main, "rev-list", "--bisect", bad, "--not", *goods)
            outcome = build(sha)
            if outcome == "fails":
                bad = sha
            elif outcome == "passes":  # one good commit covers every good commit before it
                goods = core.git(r.main, "merge-base", "--independent", *goods, sha).split()
            else:
                stopped = outcome
    left = _left(r, bad, goods)
    note = (f"first bad commit {bad[:12]}, after {_builds(len(steps))}" if result else
            f"{stopped}: {left} commits left between {_short(goods)} (passes) and {bad[:12]} (fails)")
    return {"result": result or RANGE_LEFT, "steps": steps, "goods": goods, "bad": bad, "left": left, "note": note}


def register(sub) -> None:
    s = sub.add_parser("try", help="phase 0 of an investigate run: one more way to reproduce the Incident, in order")
    s.add_argument("key")
    s.add_argument("rung", choices=(*RUNGS, SET_ASIDE))
    s.add_argument("what", nargs="?", default="", help="what is tried, in a few words; for set-aside, why")
    s.add_argument("--cmd", help="the check: it runs on a scratch worktree of the deployed ref, and a failure reproduces it")
    s.add_argument("--method", choices=sorted(core.CMD_METHODS), default="unit", help="how --cmd runs (default unit)")
    s.add_argument("--recorded", action="store_true", help="the last recording check decides it (iOS)")
    s.add_argument("--times", type=int, help="repeat: how often --cmd runs at most")
    s.add_argument("--skip", help="why this rung does not apply")
    s.set_defaults(fn=cmd_try)
    s = sub.add_parser("bisect", help="phase 0: find the first bad commit between the control ref and the deployed ref")
    s.add_argument("key")
    s.set_defaults(fn=cmd_bisect)
