"""Learning loop for harness.py: owner events, per-run scorecards, the scoreboard, and retro records.

Registered by `register(sub)`. Scorecards are written by `done` and refreshed by owner events and cleanup.
Missing data is "unknown", never zero. Runs are compared only within one harness version.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
from pathlib import Path

import app_notes
import core
import diagnosis
import flaky
import forward_port
import owner_fix
import owner_token
import questions
import review_rounds
import risk
import stale_base
import token_use
import verification
import verifier_reviews
import verify_index

GRADES = "ABCD"
RETRO_EVERY = 5
MAX_CHECKS = 30
RETIRE_AFTER_RUNS = 90
LAYERS = ("plan", "review", "verify", "spec", "tooling", "unknown")
EVENT_KINDS = ("fix", "correction", "change-request", "plan-defect")
CI_FIX = "ci-fix"  # what `harness ci-fix` records beside them: no word of the owner's, so no Grade and no Escape


# ---------------------------------------------------------------- run lookup (active or archived)

def run_dir(key: str) -> tuple[object, Path]:
    r = core.Run(key)
    if r.exists():
        return r, r.dir
    archived = sorted((r.main / "task" / "_archive").glob(f"{key}*"))
    if archived and (archived[-1] / "state.yaml").exists():
        return r, archived[-1]
    raise core.Usage(f"no run folder for {key} (active or archived)")


def all_run_dirs(main: Path) -> list[Path]:
    dirs = [p.parent for p in (main / "task").glob("*/state.yaml") if p.parent.name != "_archive"]
    dirs += [p.parent for p in (main / "task" / "_archive").glob("*/state.yaml")]
    return sorted(dirs)


# ---------------------------------------------------------------- owner events

def events(d: Path) -> list[dict]:
    p = d / "owner-events.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


# ---------------------------------------------------------------- device results

DEVICE_RESULTS = "device-results.jsonl"


def device_results(d: Path) -> dict[str, dict]:
    """Item id → the owner's latest device result. Kept apart from the proofs and the companion rows."""
    p = d / DEVICE_RESULTS
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
    return {row["item"]: row for row in rows}


def device_owed(r: core.Run, d: Path) -> list[str]:
    """Device items the owner still owes a result on: not passed on the device, not waived, no result recorded."""
    intent = d / "intent.md"
    if not intent.exists():
        return []
    items = core.parse_intent_items(intent.read_text())
    waivers = verify_index.run_waivers(r, items)
    proofs_path = d / "verify" / "proofs.jsonl"
    rows = [json.loads(l) for l in proofs_path.read_text().splitlines() if l.strip()] if proofs_path.exists() else []
    latest = {p["item"]: p for p in rows if not p.get("companion")}
    done = device_results(d)
    owed = []
    for it in items:
        if it["method"].split(":")[0] != "device" or it["id"] in done:
            continue
        proof = latest.get(it["id"])
        if (proof or {}).get("result") == "pass" or core.proof_is_waived(it, proof, waivers):
            continue
        owed.append(it["id"])
    return owed


def proof_line(item: dict, row: dict) -> str:
    word = "PASS" if row["result"] == "pass" else "FAIL"
    note = f": {row['note']}" if row.get("note") else ""
    attested = " · Run-attested" if row["result"] == "pass" else ""
    return f"- {item['id']} {item['method']} — {word} (owner device result{note}){attested}"


def with_device_line(body: str, item: dict, row: dict) -> str:
    """The PR body with this item's `## Proof` line replaced by the owner's result."""
    lines = body.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"^##\s+Proof\b", l)), None)
    if start is None:
        return body.rstrip("\n") + f"\n\n## Proof\n{proof_line(item, row)}\n"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    mine = [i for i in range(start + 1, end) if re.search(rf"\b{item['id']}\b", lines[i])]
    new = proof_line(item, row)
    if mine:
        lines[mine[0]] = new
        for i in reversed(mine[1:]):
            del lines[i]
    else:
        last = max((i for i in range(start + 1, end) if lines[i].strip()), default=start)
        lines.insert(last + 1, new)
    return "\n".join(lines) + "\n"


def cmd_device_result(a) -> int:
    r, d = run_dir(a.key)
    given = owner_token.said(a.kind, a.text, a.note, layer=a.layer)
    if given.get("result") not in ("pass", "fail"):
        raise core.Usage("usage: harness owner <T> device-result <item> pass|fail")
    item_id, result = given["item"], given["result"]
    if a.layer and result != "fail":
        raise core.Usage("--layer goes with a failed device result")
    items = {i["id"]: i for i in core.parse_intent(d / "intent.md")}
    if item_id not in items:
        raise core.Usage(f"{item_id} is not an acceptance item ({', '.join(items)})")
    item = items[item_id]
    if item["method"].split(":")[0] != "device":
        raise core.Usage(f"{item_id} is planned as [{item['method']}]; a device result is only for a device item")
    with owner_token.use(r, a.kind, given) as said:
        note, layer = said.get("words", ""), said.get("layer", "")
    row = {"item": item_id, "result": result, "note": note, "at": core.now()}
    with (d / DEVICE_RESULTS).open("a") as f:
        f.write(json.dumps(row) + "\n")
    with (d / "journal.md").open("a") as f:
        f.write(f"- {row['at']} **found** owner device result {item_id} {result}: {note or '-'}\n")
    if result == "fail":
        text = f"{item_id} failed on the device: {note}"
        with (d / "owner-events.jsonl").open("a") as f:
            f.write(json.dumps({"kind": "change-request", "text": text, "layer": layer, "at": row["at"]}) + "\n")
    card = write_scorecard(r, d)
    print(f"RECORDED device result {item_id} {result} · grade now {card['grade']}")
    state = core.read_state(d / "state.yaml")
    if d != r.dir or not state.pr:
        print("PR body not updated: no live run with a PR")
        return 0
    v = core.pr_view(r)
    if not v:
        raise core.Fail("could not read the PR body; the result is recorded, update the PR by hand")
    body_file = d / "pr-body.md"
    import ci_proofs  # it reads modules that read this one
    body = with_device_line(ci_proofs.strip(v.get("body", "")), item, row)
    if "risk" not in core.sections(body):  # delivered before PR bodies carried the section
        body += "\n## Risk\n" + "\n".join(risk.lines(r)) + "\n"
    body_file.write_text(body)
    import pull_request  # it reads this module, so not at load time
    return pull_request.cmd_pr(argparse.Namespace(key=a.key, title="", body_file=str(body_file), forward_port=False))


def cmd_waive(a) -> int:
    """Record the owner's Waiver of one risk item, where the run cannot write (ADR 0007)."""
    r = core.Run(a.key).require()
    given = owner_token.said(a.kind, a.text, a.note)
    item = given.get("item", "")
    what = owner_token.waivable(r, item)
    with owner_token.use(r, a.kind, given, {"what": what}) as said:
        verification.waive(r.main, r.key, item, what, said["words"])
    r.journal("decided", f"owner waived {item}: {said['words']}")
    print(f"WAIVED {item}: \"{said['words']}\"")
    return 0


def cmd_app_notes(a) -> int:
    """Add the notes a run proposed to the repo's App notes, as the owner's token says."""
    r = core.Run(a.key).require()
    given = owner_token.said(a.kind, a.text, a.note)
    with owner_token.use(r, a.kind, given, {"notes": app_notes.mark(app_notes.proposed(r))}) as said:
        text = app_notes.proposal(r)
        kept = app_notes.keep(r, text)
    lines = len(text.splitlines())
    r.journal("decided", f"owner kept {lines} line(s) of app notes: {said['words']}")
    print(f"KEPT {lines} line(s) of app notes in {kept}")
    return 0


def cmd_accept_retry_pass(a) -> int:
    """Record that the owner accepts one retry-pass whose output named no test."""
    r = core.Run(a.key).require()
    given = owner_token.said(a.kind, a.text, a.note, build=a.build)
    if not given.get("cmd") or not given.get("build"):
        raise core.Usage('usage: harness owner <T> accept-retry-pass "<the command>" --build <build>')
    row = flaky.nameless_row(r.dir, given["cmd"], given["build"])
    with owner_token.use(r, a.kind, given, {"row": str(row)}) as said:
        flaky.accept(r, row, given["cmd"], given["build"], said["words"], core.now())
    r.journal("decided", f"owner accepted the retry-pass of `{given['cmd']}` on {given['build']}: {said['words']}")
    print(f"ACCEPTED the retry-pass of `{given['cmd']}`: name the command in the PR body and the handoff")
    return 0


def cmd_owner(a) -> int:
    """Record what the owner did. A verb that opens a gate takes an Owner token, and what the token says is recorded.

    `fix` and `correction` are escapes: a layer missed them.
    """
    if a.build and a.kind != owner_token.ACCEPT:
        raise core.Usage("--build is for accept-retry-pass")
    if a.question is not None and a.kind not in ("another-round", owner_token.PORT, owner_token.RAISE):
        raise core.Usage("--question goes with another-round, forward-port and raise")
    if a.diagnosis is not None and a.kind not in diagnosis.ANSWERS:
        raise core.Usage("--diagnosis goes with go, redirect and stop")
    own = {"device-result": cmd_device_result, owner_token.WAIVE: cmd_waive, owner_token.ACCEPT: cmd_accept_retry_pass,
           owner_token.NOTES: cmd_app_notes, owner_token.PORT: forward_port.cmd_choice,
           owner_token.RAISE: owner_token.cmd_raise}
    if a.kind in own:
        return own[a.kind](a)
    if a.note:
        raise core.Usage("--note is for device-result and accept-retry-pass")
    if a.base and a.kind != "go":
        raise core.Usage("--base goes with a `go` that builds")
    given = owner_token.said(a.kind, a.text, layer=a.layer, base=a.base)
    if a.kind in owner_token.VERBS:
        return with_token(a, given)
    if not given.get("words"):
        raise core.Usage(f"{a.kind} needs the owner's words")
    if a.kind == "correction" and not a.layer:
        raise core.Usage(f"a {a.kind} is an escape: --layer names what should have caught it ({', '.join(LAYERS)})")
    return record_event(a.key, a.kind, given)


def with_token(a, given: dict) -> int:
    """`go`, `redirect`, `stop`, `another-round` and `fix`."""
    r, _ = run_dir(a.key)
    now = {}
    at_once = a.question is not None or a.diagnosis is not None
    if a.kind == "another-round":
        now = {"question": a.question if at_once else owner_token.question(r.state(), a.kind)}
        if not now["question"]:
            raise core.Usage("no review round is waiting on the owner")
    if a.kind in diagnosis.ANSWERS:
        diagnosis.answerable(r.require(), a.kind)  # a gate is only answered on a live run
    if a.kind == "go":
        now = {"read": diagnosis.fingerprint(r)}
    if at_once and a.kind in diagnosis.ANSWERS:
        now["gate"] = a.diagnosis
    with owner_token.use(r, a.kind, given, now, at_once) as said:
        blocked = ""
        if a.kind in diagnosis.ANSWERS:
            blocked = diagnosis.answer(r, a.kind, said)  # a refused `go` records nothing
        if a.kind == "another-round":
            with owner_token.still_asked(r, a.kind, now["question"], at_once):
                review_rounds.allow_round(r)
        if a.kind == "fix":
            owner_fix.record(r, said)
    return record_event(a.key, a.kind, said, blocked)


def record_event(key: str, kind: str, said: dict, blocked: str = "") -> int:
    r, d = run_dir(key)
    ev = {"kind": kind, "text": said["words"], "layer": said.get("layer", ""), "at": core.now()}
    with (d / "owner-events.jsonl").open("a") as f:
        f.write(json.dumps(ev) + "\n")
    if kind not in diagnosis.ANSWERS:  # the gate has already journaled its answer
        with (d / "journal.md").open("a") as f:
            f.write(f"- {ev['at']} **found** owner {kind}: {ev['text']} (missed by {ev['layer'] or '-'})\n")
    if kind == "fix":
        with core.hold_state(d):
            state = core.read_state(d / "state.yaml")
            if state.status in core.FINISHED_STATUSES:
                # A fix round makes the run active again, so the main-checkout guard and `done` apply to it.
                core.write_state(d / "state.yaml", state.update(status="work"))
    if kind == "fix" and r.exists():
        path = d / "reports" / "reviews.json"
        count = len(json.loads(path.read_text())) if path.is_file() else 0
        review_rounds.reset_cap(r, count)
    card = write_scorecard(r, d)
    print(f"RECORDED owner {kind} · grade now {card['grade']}")
    if kind in ("go", "redirect") and (waits := stale_base.wait_problems(r.state())) and not (
            blocked.startswith(f"{questions.asked(r).get('id')}:")):  # the line below says that one
        print(f"STILL OPEN, and the {kind} does not answer it, so stop here until it is answered: {'; '.join(waits)}")
    if blocked:
        print(f"BLOCKED by {blocked}")
        return 3
    return 0


def owed_lines(main: Path) -> list[str]:
    out = []
    for d in all_run_dirs(main):
        state = core.read_state(d / "state.yaml")
        if state.status not in {*core.FINISHED_STATUSES, "cleaned"}:
            continue
        owed = device_owed(core.Run(state.ticket or d.name, main), d)
        if owed:
            out.append(f"{state.ticket or d.name} {state.pr or '(no PR)'} "
                       f"owes a device result: {', '.join(owed)}")
    return out


def cmd_task_status(a) -> int:
    lines = owed_lines(core.main_root())
    print("\n".join(lines) if lines else "no finished run owes a device result")
    return 0


# ---------------------------------------------------------------- review-check drafts

RC_DRAFT = "rc-draft.md"
RC_DECISIONS = "rc-decisions.jsonl"


def pending_check(d: Path) -> tuple[int, dict] | None:
    """The oldest review-layer change request the owner has not accepted or rejected, with its event number."""
    p = d / RC_DECISIONS
    decided = {json.loads(l)["event"] for l in p.read_text().splitlines() if l.strip()} if p.exists() else set()
    return next(((n, e) for n, e in enumerate(events(d))
                 if e["kind"] == "change-request" and e.get("layer") == "review" and n not in decided), None)


def draft_marker(n: int) -> str:
    return f"<!-- change-request {n} -->"


def draft_check(d: Path) -> str:
    """Write the pending draft and return it. A draft already there for this request keeps the owner's edits."""
    path = d / "reports" / RC_DRAFT
    pending = pending_check(d)
    if not pending:
        return ""
    n, ev = pending
    if path.exists() and path.read_text().startswith(draft_marker(n)):
        return path.read_text()
    note = " ".join(ev["text"].split())
    text = (f"{draft_marker(n)}\n### RC-draft\n"
            f"Trigger: a diff like the one behind this owner change request: {note}\n"
            f"Check: Confirm this diff does not repeat that problem.\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return text


def next_check_number(main: Path) -> int:
    """One past the highest heading, counting retired checks in the notes so a number is never reused."""
    files = [main / ".harness" / "review-checks.md", *(main / ".harness" / "notes").glob("*.md")]
    used = [int(n) for p in files if p.exists() for n in re.findall(r"(?m)^###\s+RC-(\d+)", p.read_text())]
    return max(used, default=0) + 1


def append_check(main: Path, trigger: str, check: str) -> str:
    path = main / ".harness" / "review-checks.md"
    before = path.read_text() if path.exists() else ""
    gap = "" if not before else "\n" if before.endswith("\n") else "\n\n"
    name = f"RC-{next_check_number(main)}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{before}{gap}### {name}\n{trigger}\n{check}\n")
    # The owner asked for this edit to the main checkout, so no run's tripwire should report it.
    dirt = core.git(main, "status", "--porcelain", "--", ".harness/review-checks.md", check=False)
    if dirt:
        # `git` strips its output, so a status line reads with or without its leading space.
        for snap in (main / "task").glob("*/tripwire.txt"):
            with snap.open("a") as f:
                f.write(f"{dirt}\n {dirt}\n")
    return name


def cmd_rc(a) -> int:
    r, d = run_dir(a.key)
    path = d / "reports" / RC_DRAFT
    pending = pending_check(d)
    if not pending or not path.exists() or not path.read_text().startswith(draft_marker(pending[0])):
        raise core.Usage(f"no review-check draft for {a.key}: `harness done {a.key}` writes one after "
                      "`owner … change-request --layer review`")
    n, _ = pending
    reason = " ".join((a.reason or "").split())
    if a.action == "reject":
        if not reason:
            raise core.Usage("rc reject needs --reason")
        row = {"event": n, "decision": "rejected", "reason": reason}
        said = f"REJECTED review-check draft: {reason}"
    else:
        if reason:
            raise core.Usage("--reason is for rc reject")
        lines = path.read_text().splitlines()
        parts = [next((l.strip() for l in lines if l.startswith(f"{label}:") and l.split(":", 1)[1].strip()), "")
                 for label in ("Trigger", "Check")]
        if not all(parts):
            raise core.Usage(f"{path} needs one filled `Trigger:` line and one filled `Check:` line")
        name = append_check(r.main, *parts)
        row = {"event": n, "decision": "accepted", "check": name}
        said = f"ACCEPTED {name} into .harness/review-checks.md"
    with (d / RC_DECISIONS).open("a") as f:
        f.write(json.dumps({**row, "at": core.now()}) + "\n")
    with (d / "journal.md").open("a") as f:
        f.write(f"- {core.now()} **decided** {said}\n")
    path.unlink()
    print(said)
    return 0


# ---------------------------------------------------------------- scorecard

def grade(ev: list[dict]) -> str:
    n = {k: sum(e["kind"] == k for e in ev) for k in EVENT_KINDS}
    if n["fix"] >= 2 or n["correction"] >= 2:
        return "D"
    if n["fix"] == 1 or n["change-request"] or n["plan-defect"]:
        return "C"
    if n["correction"] == 1:
        return "B"
    return "A"


def hours(a: str, b: str) -> float | str:
    try:
        return round((dt.datetime.fromisoformat(b) - dt.datetime.fromisoformat(a)).total_seconds() / 3600, 2)
    except (TypeError, ValueError):
        return "unknown"


def needs_you(d: Path) -> dict:
    p = d / "handoff.md"
    if not p.exists():
        return {}
    text = p.read_text()
    return {tag.strip("[]"): len(re.findall(rf"(?m)^\s*[-*\d.]*\s*\{tag[:-1]}\]", text))
            for tag in ("[device]", "[product]", "[approval]", "[risk]")}


REJECTION_REASONS = ("wrong", "intentional", "not-worth-it")


def rejection_counts(reviews: list[dict]) -> dict:
    """Per reviewer kind: findings filed, fixed, and rejected by reason.

    A rejection with no reason, or a reason from before this list existed, is `unknown`.
    It is not counted as zero and it is not folded into one of the three reasons.
    """
    out: dict = {}
    for rv in reviews:
        row = out.setdefault(rv["kind"], {
            "filed": 0, "fixed": 0,
            "rejected": {reason: 0 for reason in (*REJECTION_REASONS, "unknown")},
        })
        for finding in rv.get("findings", []):
            row["filed"] += 1
            status = finding.get("status")
            if status == "fixed":
                row["fixed"] += 1
            elif status == "rejected":
                reason = finding.get("reason")
                row["rejected"][reason if reason in REJECTION_REASONS else "unknown"] += 1
    return out


def verified(r, d: Path, s: core.State, ev: list[dict], history: list[dict]) -> dict | None:
    """The passing Verification this run stands on now, or None. A later failure, fix or commit ends it."""
    record = history[-1] if history else None
    if not record or record.get("result") != verification.PASS:
        return None
    if any(e["kind"] == "fix" and not e.get("incident") and not _after(record["at"], e.get("at")) for e in ev):
        return None  # reopened since. An Incident's escape does not reopen the run it lands on
    if d == r.dir and s.worktree and Path(s.worktree).exists() and core.git_run(
            r.main, "merge-base", "--is-ancestor", r.head(), record["head"]).returncode:
        return None
    return record


def decided(record: dict) -> dict:
    """What the Verifier decided, in a Scorecard's words. An item only the run vouches for is not counted as proven."""
    results = [row["result"] for row in record.get("proofs") or [] if not row.get("companion")]
    return {
        "evidence": "verification", "verified_head": record["head"],
        "items": len(results), "proven": results.count("PASS"), "run_attested": results.count("RUN-ATTESTED"),
        "not_verified": results.count("NOT-VERIFIED"),
        "known_red": [res["name"] for res in record.get("checks") or [] if res["result"] == "KNOWN-RED"],
        "tests": record.get("test_count") or {}}


def overstated(history: list[dict]) -> list[dict]:
    """Every result this run called passed and the Verifier found false: an Escape of layer `run`, kept apart from the
    owner's, so it changes no Grade. A second Verification of the same head replaces what the first one said."""
    return [{**row, "layer": "run", "head": record["head"], "at": record["at"]}
            for record in history for row in record.get("overstated") or []]


def ci_fixes(ev: list[dict]) -> dict:
    """How often CI or the base sent the delivered PR back, and how often CI was only restarted."""
    found = [e for e in ev if e["kind"] == CI_FIX]
    reruns = sum(bool(e.get("rerun")) for e in found)
    return {"fixes": len(found) - reruns, "reruns": reruns, "events": found}


def write_scorecard(r, d: Path) -> dict:
    try:
        risk.lines(r)
    except (core.Usage, OSError):
        pass
    s = core.read_state(d / "state.yaml")
    reviews = json.loads((d / "reports" / "reviews.json").read_text()) if (d / "reports" / "reviews.json").exists() else []
    findings = [f for rv in reviews for f in rv["findings"]]
    proofs_path = d / "verify" / "proofs.jsonl"
    rows = [json.loads(l) for l in proofs_path.read_text().splitlines() if l.strip()] if proofs_path.exists() else []
    latest = {}
    for p in rows:
        # A companion sits beside the device result. It is not that result.
        if p.get("companion"):
            continue
        latest[p["item"]] = p
    checks_path = d / "verify" / "checks.json"
    checks = json.loads(checks_path.read_text()) if checks_path.exists() else {}
    clarify = core.parse_clarify(core.clarify_path(r)) if s.hub_slug or (d / "clarify.md").exists() else []
    ev = events(d)
    history = verification.history(r.main, s.ticket or r.key)
    record = verified(r, d, s, ev, history)
    card = {
        "ticket": s.saved(core.State.ticket, None), "version": s.saved(core.State.harness_version, "unknown"),
        "adapter": core.load_config(r.main)["adapter"].get("name", "generic"), "lane": s.lane or "unknown",
        "kind": token_use.kind_of(s), "escalated": s.lane_reason.startswith("escalated"),
        "review_depth": risk.depth(s, risk.areas(d / "intent.md"), risk.snapshot(r)),
        "sensitive_paths": risk.snapshot(r),
        "size": risk.size_line(s) or "unknown",
        "one_way": risk.one_way(s),
        "started": s.saved(core.State.started, None), "claimed": s.claimed, "delivered": s.delivered,
        "pr": s.pr,
        "hours_to_pr": hours(s.started, finished_at(s.text)) if finished_at(s.text) and not s.closed_verdict else "unknown",
        # A run with no Lane has no required reviewers yet, so no round can be complete.
        "review_rounds": 0 if review_rounds.lane_problem(s) else review_rounds.round_count(
            review_rounds.counted(reviews, s),
            review_rounds.required(s, security=bool(review_rounds.security_triggers(r)))) + s.review_returns,
        "verifier_reviews": verifier_reviews.cost(r.main, s.ticket or r.key),
        "rejections": rejection_counts(reviews),
        "pre_existing": review_rounds.pre_existing_counts(reviews),
        "findings": {sev: sum(f["severity"] == sev for f in findings) for sev in ("P1", "P2", "P3")},
        "review_check_raises": sum(bool(f.get("raised")) for f in findings),
        "checks_fired": sorted({f["check"] for f in findings if f.get("check")}),
        "items": len(latest), "proven": sum(p["result"] == "pass" for p in latest.values()),
        "not_verified": sum(p["result"] == "not-verified" for p in latest.values()),
        "known_red": [c["name"] for c in checks.get("results", []) if c.get("known_red")],
        "needs_you": needs_you(d),
        "questions": {"asked": len(clarify), "blocking": sum(q.get("blocking") == "true" for q in clarify)},
        # A redirect is feedback on the Diagnosis. It is counted, and does not lower the grade.
        "owner": {k: sum(e["kind"] == k for e in ev)
                  for k in (*EVENT_KINDS, *[
                      name for name in ("redirect", "another-round")
                      if any(e["kind"] == name for e in ev)])},
        "escapes": [e for e in ev if e["kind"] in ("fix", "correction")],
        "overstated": overstated(history),
        "claims": token_use.claims(history),
        **token_use.cap_notes(r.main, s.ticket or r.key),
        "ci_fix": ci_fixes(ev),
        "grade": grade(ev),
        "tokens": transcript_tokens(r, s, token_use.Parts(token_use.starts(r, d, s, reviews))),
        # The numbers above are the run's own word until a Verification has decided them.
        "evidence": "no PR" if s.closed_verdict and not s.pr else "run",
        **(decided(record) if record else {}),
    }
    (d / "scorecard.json").write_text(json.dumps(card, indent=2))
    return card


# ---------------------------------------------------------------- tokens (best effort)

def transcript_dirs(main: Path) -> list[Path]:
    base = Path(os.environ.get("HARNESS_TRANSCRIPTS", Path.home() / ".claude" / "projects"))
    escaped = re.sub(r"[^A-Za-z0-9]", "-", str(main))
    return [p for p in base.glob(f"{escaped}*") if p.is_dir()] if base.exists() else []


def transcript_tokens(r, s: core.State, parts: token_use.Parts | None = None) -> dict | str:
    """Tokens of the sessions that ran this ticket (a user message names `/harness:build <T>`), deduped by message id.

    With `parts` also where they went. Autopilot asks for the total alone, on each pass.
    """
    key = s.ticket
    if not key:
        return "unknown"
    pattern = re.compile(rf"/(?:harness:)?build\s+(?:--investigate\s+)?{re.escape(key)}\b|harness\.py\"?\s+\w[\w-]*\s+{re.escape(key)}\b")
    totals, seen, sessions = dict.fromkeys(token_use.COUNTS, 0), set(), 0
    for folder in transcript_dirs(r.main):
        for f in sorted(folder.glob("*.jsonl")):
            text = f.read_text(errors="ignore")
            if not pattern.search(text):
                continue
            sessions += 1
            files = [f, *sorted((folder / f.stem).rglob("*.jsonl"))]  # the session's subagent transcripts
            for tf in files:
                for line in (text if tf == f else tf.read_text(errors="ignore")).splitlines():
                    try:
                        row = json.loads(line)
                        msg = row.get("message") or {}
                    except json.JSONDecodeError:
                        continue
                    usage, mid = msg.get("usage"), msg.get("id")
                    if not usage or not mid or mid in seen:
                        continue
                    seen.add(mid)
                    used = {"input": usage.get("input_tokens", 0), "output": usage.get("output_tokens", 0),
                            "cache_read": usage.get("cache_read_input_tokens", 0),
                            "cache_write": usage.get("cache_creation_input_tokens", 0)}
                    for name in totals:
                        totals[name] += used[name]
                    if parts:
                        parts.add(row, used, aside=tf != f or bool(row.get("isSidechain")))
    return {**totals, "sessions": sessions, **(parts.found() if parts else {})} if sessions else "unknown"


# ---------------------------------------------------------------- scoreboard and retro due

def retro_log(main: Path) -> list[dict]:
    p = main / ".harness" / "retro.json"
    return json.loads(p.read_text()) if p.exists() else []


# Scorecard keys that were renamed: the name in an older Scorecard, and the one it has now.
RENAMED_KEYS = {"lesson_floor_raises": "review_check_raises"}


def read_card(path: Path) -> dict:
    """A saved Scorecard, with the keys of an older one under their names of today. Its kind is then the run's."""
    card = {RENAMED_KEYS.get(key, key): value for key, value in json.loads(path.read_text()).items()}
    if "kind" not in card:
        kind = token_use.kind_of(core.read_state(path.parent / "state.yaml"))
        card["kind"] = kind if kind != token_use.UNKNOWN else card.get("lane", kind)
    return card


def cards(main: Path) -> list[dict]:
    saved = (d / "scorecard.json" for d in all_run_dirs(main))
    return [read_card(path) for path in saved if path.exists()]


def finished_at(record: dict) -> str:
    """When a run (its state or its scorecard) claimed done. One from before claims has only `delivered`."""
    return record.get("claimed") or record.get("delivered") or ""


def since_last_retro(main: Path) -> list[dict]:
    log = retro_log(main)
    return [c for c in cards(main) if finished_at(c) and not covered(log, c)]


def covered(log: list[dict], card: dict) -> bool:
    """Whether a retro has seen this run, escapes included: one recorded afterwards brings the run back."""
    seen = [entry for entry in log if card["ticket"] in entry.get("runs", [])]
    if not seen:
        return False
    last, escapes = seen[-1], card.get("escapes", [])
    if "escapes" in last:
        return len(escapes) <= last["escapes"].get(card["ticket"], 0)
    return not any(_after(e.get("at"), last.get("at")) for e in escapes)  # an entry from before the count


def _after(a: str | None, b: str | None) -> bool:
    try:
        return dt.datetime.fromisoformat(a) > dt.datetime.fromisoformat(b)
    except (TypeError, ValueError):
        return False


def retro_due_line(main: Path) -> str:
    pending = since_last_retro(main)
    return f"RETRO DUE: {len(pending)} finished runs since the last retro — run /harness:retro" if len(pending) >= RETRO_EVERY else ""


def check_fires(main: Path) -> dict:
    counts = {}
    for c in cards(main):
        for chk in c.get("checks_fired", []):
            counts[chk] = counts.get(chk, 0) + 1
    return counts


def cmd_scorecard(a) -> int:
    r, d = run_dir(a.key)
    print(json.dumps(write_scorecard(r, d), indent=2))
    return 0


def cmd_scoreboard(a) -> int:
    main = core.main_root()
    cs = since_last_retro(main) if a.since_retro else [c for c in cards(main) if finished_at(c)]
    if a.totals and not a.json:
        raise core.Usage("--totals goes with --json: without it the scoreboard prints them anyway")
    if a.json and not a.totals:
        print(json.dumps(cs, indent=2))
        return 0
    found = token_use.totals(cs, cards(main))
    if a.json:
        print(json.dumps(found, indent=2))
        return 0
    by_version: dict[str, list[dict]] = {}
    for c in cs:
        by_version.setdefault(c["version"], []).append(c)
    for version, group in sorted(by_version.items()):
        grades = "".join(sorted(c["grade"] for c in group))
        hrs = [c["hours_to_pr"] for c in group if isinstance(c["hours_to_pr"], (int, float))]
        touches = sum(map(token_use.touches, group))
        tokens = [c["tokens"] for c in group if isinstance(c["tokens"], dict)]
        print(f"## version {version} · {len(group)} runs · grades {grades}")
        print(f"   escapes {sum(len(c['escapes']) for c in group)} · owner touches {touches} · "
              f"not verified {sum(c['not_verified'] for c in group)} · known-red {sum(len(c['known_red']) for c in group)}")
        print(f"   median hours to PR {sorted(hrs)[len(hrs) // 2] if hrs else 'unknown'} · "
              f"output tokens {sum(t['output'] for t in tokens) if tokens else 'unknown'}"
              f"{f' ({len(group) - len(tokens)} runs unknown)' if tokens and len(tokens) < len(group) else ''}")
        kinds = [c.get("evidence", "run") for c in group]  # an older Scorecard has no such key
        ended = kinds.count("no PR")
        print(f"   verified {kinds.count('verification')} · unverified {kinds.count('run')}"
              f"{f' · no PR to verify {ended}' if ended else ''} · "
              f"overstated {sum(len(c.get('overstated') or []) for c in group)}")
        sent = [(c["ticket"], e) for c in group for e in (c.get("ci_fix") or {}).get("events", [])]
        if sent:
            reruns = sum(bool(e.get("rerun")) for _, e in sent)
            print(f"   CI fixes {len(sent) - reruns} · restarts {reruns}")
        bills = [c["verifier_reviews"] for c in group if (c.get("verifier_reviews") or {}).get("reviews")]
        if bills:
            unpriced = sum(b["unpriced"] for b in bills)
            print(f"   Verifier reviews {sum(b['reviews'] for b in bills)} · "
                  f"${sum(b['usd'] for b in bills if b['usd'] != 'unknown'):.2f}"
                  f"{f' ({unpriced} with no known cost)' if unpriced else ''}")
        totals: dict = {}
        for card in group:
            for kind, row in (card.get("rejections") or {}).items():
                acc = totals.setdefault(kind, {
                    "filed": 0, "fixed": 0,
                    "rejected": {reason: 0 for reason in (*REJECTION_REASONS, "unknown")},
                })
                acc["filed"] += row.get("filed", 0)
                acc["fixed"] += row.get("fixed", 0)
                for reason in acc["rejected"]:
                    acc["rejected"][reason] += (row.get("rejected") or {}).get(reason, 0)
        for kind, row in sorted(totals.items()):
            rejected = row["rejected"]
            print(f"   {kind} filed {row['filed']} · fixed {row['fixed']} · "
                  f"rejected wrong {rejected['wrong']} intentional {rejected['intentional']} "
                  f"not-worth-it {rejected['not-worth-it']} unknown {rejected['unknown']}")
        for c in group:
            for e in c["escapes"]:
                print(f"   ESCAPE {c['ticket']} {e['kind']} missed by {e['layer']}: {e['text']}")
            for e in c.get("overstated") or []:
                print(f"   OVERSTATED {c['ticket']} {e['kind']} {e['what']} at {e['head'][:12]}: {e['why']}")
        for ticket, e in sent:
            print(f"   CI-RESTART {ticket} {e['text']} at {e['head'][:12]}: {'; '.join(e['log'])}" if e.get("rerun")
                  else f"   CI-FIX {ticket} {e['text']} at {e['head'][:12]}")
    print("\n".join(token_use.lines(found)))
    fires = check_fires(main)
    known = sorted(core.known_checks(main), key=lambda x: int(x.split("-")[1]))
    runs = len([c for c in cards(main) if finished_at(c)])
    print("\n## review checks")
    for chk in known:
        stale = " · RETIRE candidate" if runs >= RETIRE_AFTER_RUNS and not fires.get(chk) else ""
        print(f"   {chk} fired in {fires.get(chk, 0)} of {runs} runs{stale}")
    line = retro_due_line(main)
    if line:
        print("\n" + line)
    return 0


# ---------------------------------------------------------------- retro

def prose_bytes(main: Path) -> int:
    """Instruction bytes the retro must not grow: repo-local prose, excluding the review-check rows."""
    total = 0
    for p in sorted((main / ".harness").rglob("*.md")):
        if "notes" in p.relative_to(main / ".harness").parts or "retro" in p.relative_to(main / ".harness").parts:
            continue
        text = p.read_text()
        if p.name == "review-checks.md":
            text = re.sub(r"(?ms)^### RC-\d+.*?(?=^### RC-|\Z)", "", text)
        total += len(text.encode())
    for p in sorted(main.glob("docs/navigation-*.md")):
        total += len(p.read_text().encode())
    return total


def hub_snapshot() -> None:
    """Bracket a retro with a hub snapshot. No hub: retro does not write to ~/.harness."""
    import bootstrap
    if bootstrap.hub_root(core.main_root()) is None:
        return
    bootstrap.take_snapshot()


def cmd_retro(a) -> int:
    main = core.main_root()
    if a.action == "size":
        hub_snapshot()  # before the retro changes anything
        n_checks = len(core.known_checks(main))
        print(f"PROSE {prose_bytes(main)} bytes · CHECKS {n_checks}/{MAX_CHECKS}")
        return 0
    if a.action == "status":
        pending = since_last_retro(main)
        print(f"{len(pending)} finished run(s) since the last retro: {', '.join(c['ticket'] for c in pending) or '-'}")
        for entry in retro_log(main)[-1:]:
            watching = [c for c in entry.get("candidates", []) if c.get("decision") == "WATCH"]
            for c in watching:
                print(f"WATCH {c['id']} ({c.get('signal')}) — expires after {c.get('expires_after_batches', 2)} batches")
        print(retro_due_line(main) or "retro not due")
        return 0
    # record
    data = json.loads(Path(a.file).read_text())
    problems = []
    runs = data.get("runs") or [c["ticket"] for c in since_last_retro(main)]
    before = data.get("bytes_before")
    after = prose_bytes(main)
    if not isinstance(before, int):
        problems.append("bytes_before is required: run `retro size` before changing anything")
    elif after > before:
        problems.append(f"prose grew {before} → {after} bytes: no net growth (move removed text to .harness/notes/)")
    if len(core.known_checks(main)) > MAX_CHECKS:
        problems.append(f"more than {MAX_CHECKS} review checks: retire the unfired ones first")
    for c in data.get("candidates", []):
        cid, kind, dec = c.get("id", "?"), c.get("kind"), c.get("decision")
        if kind not in ("code", "check", "prose", "core"):
            problems.append(f"{cid}: kind is code | check | prose | core")
        if dec not in ("APPLY", "WATCH", "DISCARD", "PROPOSE", "RETIRE"):
            problems.append(f"{cid}: decision is APPLY | WATCH | DISCARD | PROPOSE | RETIRE")
        if kind == "core" and dec == "APPLY":
            problems.append(f"{cid}: core changes are proposed to the owner (PROPOSE), never applied by a retro")
        if kind == "check" and dec == "APPLY" and not (c.get("fired_on_escape") and c.get("misfires", 1) == 0):
            problems.append(f"{cid}: a review check applies only when the replay fired on its escape with 0 misfires")
        if kind == "prose" and dec == "APPLY" and len(c.get("signal_runs", [])) < 2:
            problems.append(f"{cid}: prose applies only after two runs show a named signal (signal_runs)")
        if dec == "RETIRE" and kind == "check":
            fires = check_fires(main).get(c.get("check", ""), 0)
            if fires:
                problems.append(f"{cid}: {c.get('check')} fired {fires} time(s); only unfired checks retire")
    retired = [c for c in data.get("candidates", []) if c.get("decision") == "RETIRE"]
    week_ago = (dt.datetime.now() - dt.timedelta(days=7)).isoformat()
    recent = sum(1 for e in retro_log(main) if e.get("at", "") >= week_ago for c in e.get("candidates", [])
                 if c.get("decision") == "RETIRE")
    if len(retired) + recent > 3:
        problems.append("at most 3 checks retire per week")
    if problems:
        print("RETRO REFUSED:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    log_path = main / ".harness" / "retro.json"
    previous_log = log_path.read_text() if log_path.exists() else None
    log = retro_log(main)
    seen = {c["ticket"]: len(c.get("escapes", [])) for c in cards(main) if c["ticket"] in runs}
    log.append({"at": core.now(), "runs": runs, "escapes": seen, "bytes_before": before, "bytes_after": after,
                "candidates": data.get("candidates", []), "escalations": data.get("escalations", [])})
    proposals = [c for c in data.get("candidates", []) if c.get("decision") == "PROPOSE"]
    proposal_path = main / ".harness" / "retro" / f"proposals-{dt.date.today()}.md" if proposals else None
    previous_proposal = proposal_path.read_text() if proposal_path is not None and proposal_path.exists() else None
    try:
        log_path.write_text(json.dumps(log, indent=2))
        if proposal_path is not None:
            proposal_path.parent.mkdir(parents=True, exist_ok=True)
            proposal_path.write_text("# Proposed core changes (owner decides)\n\n" + "\n".join(
                f"## {c['id']}\n- escape: {c.get('escape', '')}\n- change: {c.get('change', '')}\n- why code-first: "
                f"{c.get('why', '')}\n" for c in proposals))
            print(f"PROPOSALS → {proposal_path}")
        hub_snapshot()  # after the retro's changes, including this record
    except (core.Fail, core.Usage):
        # A non-zero exit means the record did not stick, so a retry cannot append it twice.
        if previous_log is None:
            log_path.unlink(missing_ok=True)
        else:
            log_path.write_text(previous_log)
        if proposal_path is not None:
            if previous_proposal is None:
                proposal_path.unlink(missing_ok=True)
            else:
                proposal_path.write_text(previous_proposal)
        raise
    print(f"RETRO RECORDED · {len(runs)} runs · prose {before} → {after} bytes")
    return 0


# ---------------------------------------------------------------- CLI

def register(sub) -> None:
    s = sub.add_parser("owner", help="record an owner event on a run (active or archived): fix, correction, …; "
                                     "go, redirect or stop answer a diagnosis gate. "
                                     "A verb that opens a gate needs an Owner token (`harness owner-token`)")
    s.add_argument("key")
    s.add_argument("kind", choices=(*EVENT_KINDS, "another-round", "device-result", owner_token.WAIVE, owner_token.ACCEPT,
                                    owner_token.NOTES, owner_token.PORT, owner_token.RAISE, *diagnosis.ANSWERS))
    s.add_argument("text", nargs="*", help="what happened; for device-result: <item> pass|fail; for waive: <item>; for "
                                           "accept-retry-pass: the command; for forward-port: nothing|bring. With a token, the words come from it")
    s.add_argument("--note", help="for device-result and accept-retry-pass: the owner's words (default: the token's)")
    s.add_argument("--build", help="for accept-retry-pass: the build `done` names")
    s.add_argument("--base", choices=diagnosis.hotfix.BASES,
                   help="for go: build the fix on this base instead of the one the Diagnosis proposes")
    s.add_argument("--question", metavar="MARK", help=f"for another-round, forward-port and raise, {owner_token.QUESTION_HELP}")
    s.add_argument("--diagnosis", metavar="MARK", help="for go, redirect and stop, only for `autopilot answer`, which adds it "
                                                       "itself: the one Diagnosis to answer")
    s.add_argument("--layer", choices=LAYERS, help="the layer that should have caught it; `review` on a change request drafts a review check")
    s.set_defaults(fn=cmd_owner)

    s = sub.add_parser("rc", help="accept or reject the review check `done` drafted")
    s.add_argument("action", choices=["accept", "reject"])
    s.add_argument("key")
    s.add_argument("--reason", help="why the draft is rejected")
    s.set_defaults(fn=cmd_rc)

    s = sub.add_parser("task-status", help="finished runs that still owe a device result")
    s.set_defaults(fn=cmd_task_status)

    s = sub.add_parser("scorecard", help="(re)write and print a run's scorecard")
    s.add_argument("key")
    s.set_defaults(fn=cmd_scorecard)

    s = sub.add_parser("scoreboard", help="aggregate scorecards per harness version; where the tokens went; review-check fires")
    s.add_argument("--since-retro", action="store_true")
    s.add_argument("--json", action="store_true", help="the Scorecards themselves, as a list")
    s.add_argument("--totals", action="store_true",
                   help="with --json: the numbers per kind of run, at a Run cap and per day instead of the list")
    s.set_defaults(fn=cmd_scoreboard)

    s = sub.add_parser("retro", help="retro: size (prose bytes), status, or record a retro (validated)")
    s.add_argument("action", choices=["size", "status", "record"])
    s.add_argument("--file", help="retro JSON (record)")
    s.set_defaults(fn=cmd_retro)
