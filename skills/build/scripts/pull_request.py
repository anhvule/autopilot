"""The draft PR: what its body must say about each item, and the command that opens or updates it."""
from __future__ import annotations

import re
from pathlib import Path

import ci_proofs
import core
import diagnosis
import docs_pass
import flaky
import forward_port
import hotfix
import learn
import owner_fix
import probes
import review_rounds
import risk
import stale_base
import verify_index


def index_states(r: core.Run) -> dict[str, str]:
    """Each item the verify index holds as something other than a pass, with that state.

    An item with no proof yet is left to `done`. An owner's device result is a pass the index does not hold.
    """
    seen = learn.device_results(r.dir)
    return {row["id"]: row["state"] for row in verify_index.verify_problems(r)[2]
            if row["state"] not in ("PASS", "MISSING") and seen.get(row["id"], {}).get("result") != "pass"}


def forward_states(r: core.Run) -> dict[str, str]:
    """The same for the Forward-port, whose proofs are kept apart. A Waiver holds on both PRs."""
    waived, out = verify_index.waived_ids(r), {}
    for item, row in forward_port.latest(r).items():
        if item in waived:
            out[item] = "WAIVED"
        elif row["result"] == "not-verified":
            out[item] = f"not verified: {row['note']}"
        elif row["result"] == "fail":
            out[item] = "FAIL"
    return out


def pr_body_problems(r: core.Run, body: str, forward: bool = False) -> list[str]:
    """What a draft PR body of this run lacks. `forward`: the Forward-port's body."""
    body = ci_proofs.strip(body)
    items = forward_port.body_items(r) if forward else core.parse_intent(r.dir / "intent.md")
    sec = core.sections(body)
    problems = [f"PR body missing `## {s}`" for s in ("What", "Proof", "Notes") if s.lower() not in sec]
    proof = sec.get("proof", "")
    held = forward_states(r) if forward else index_states(r)
    for i in items:
        lines = verify_index.item_lines(proof, i["id"])
        if not lines:
            problems.append(f"`## Proof` has no line for {i['id']}")
            continue
        state = held.get(i["id"], "")
        said = any(verify_index.line_says_pass(line) for line in lines)
        if state == "WAIVED":
            if not any(re.search(r"\bWAIVED\b", line) for line in lines):
                problems.append(f"`## Proof` must show {i['id']} as WAIVED")
            if said:
                problems.append(f"`## Proof` shows {i['id']} as PASS; a waiver is WAIVED")
        elif said and state:
            problems.append(f"`## Proof` shows {i['id']} as PASS; the index holds it as {state}")
    if not forward:
        problems += verify_index.undisclosed(proof, verify_index.run_attested(r))
        problems += owner_fix.body_problems(body, owner_fix.states(r))
        problems += forward_port.body_problems(r, body)
    problems += risk.problems(r, body)
    notes = sec.get("notes", "")
    for finding in review_rounds.pre_existing_of(core.load_reviews(r), ("P3",)):
        if finding["id"] not in notes:
            problems.append(f"`## Notes` must name pre-existing {finding['id']}")
    problems += [f"PR body does not name flaky test {t}" for t in flaky.unnamed(body, flaky.names(r.dir))]
    problems += [f"PR body does not name the retry-pass the owner accepted: {cmd}"
                 for cmd in flaky.unnamed_commands(body, flaky.accepted(r.dir))]
    if re.search(r"(generated with|co-authored-by)", body, re.I):
        problems.append("PR body carries tool attribution; registry convention is none")
    return problems


def cmd_pr(a) -> int:
    r = core.Run(a.key).require()
    stale_base.settle(r)
    s = r.state()
    body_file = Path(a.body_file).expanduser().resolve()  # gh runs in the run root, not where the caller stood
    if not body_file.is_file():
        raise core.Usage(f"--body-file not found: {a.body_file}")
    if a.forward_port:
        return forward_port.open_pr(a, r, body_file)
    body = body_file.read_text()
    problems = diagnosis.build_problems(r)
    problems += pr_body_problems(r, body)
    problems += docs_pass.run_problems(r, body)  # not in `pr_body_problems`: a Forward-port's body is not asked
    problems += probes.pasted_problems(r, f"{a.title}\n{body}", "the PR title or body")
    if r.dirty():
        problems.append("worktree has uncommitted changes")
    if problems:
        print("PR REFUSED:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    if hotfix.is_hotfix(s) and not s.pr:
        blocked = hotfix.settle(r)
        if blocked:
            print(f"PR REFUSED:\nBLOCKED by {blocked}")
            return 3
        s = r.state()
    full = ci_proofs.with_block(r, body)
    if full != body:  # the caller's file stays as it was written
        body_file = r.dir / "logs" / "pr-body-sent.md"
        body_file.parent.mkdir(exist_ok=True)
        body_file.write_text(full)
    remote = r.config["repo"]["remote"]
    core.git(r.root, "push", "--quiet", "-u", remote, s.must(core.State.branch))
    if s.pr:
        p = core.gh("pr", "edit", s.pr, "--body-file", str(body_file), cwd=r.root)
        if p.returncode != 0:
            raise core.Usage(f"gh pr edit failed: {p.stderr.strip()}")
        print(f"PR UPDATED {s.pr}")
        return 0
    p = core.gh("pr", "create", "--draft", "--base", s.must(core.State.base), "--head", s.must(core.State.branch),
                "--title", a.title, "--body-file", str(body_file), cwd=r.root)
    if p.returncode != 0:
        raise core.Usage(f"gh pr create failed: {p.stderr.strip()}")
    url = p.stdout.strip().splitlines()[-1]
    r.set(pr=url)
    r.journal("shipped", f"draft PR {url}")
    print(f"PR DRAFT {url}")
    return 0
