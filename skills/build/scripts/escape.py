"""A culprit PR from an earlier harness run: the Incident is an Escape on that run's scorecard.

`h` is the harness module, passed in the way `learn` takes it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import probes

PR_REF = re.compile(r"^(?:#?(\d+)|https?://\S+/pull/(\d+)/?)$")
TEXT_MAX = 300


def incident_text(h, r) -> str:
    """The first paragraph the owner reported, scrubbed."""
    path = r.dir / "inputs.md"
    lines: list[str] = []
    for line in path.read_text(errors="replace").splitlines() if path.exists() else []:
        if line.strip() and not line.startswith("#"):
            lines.append(line.strip())
        elif lines:
            break
    text = " ".join(probes.scrub(h, r, "\n".join(lines)).split()) or "see its Diagnosis"
    return text if len(text) <= TEXT_MAX else text[:TEXT_MAX - 3] + "..."


def find_run(h, r, culprit: str) -> Path | None:
    """The run folder, active or archived, that delivered this PR."""
    import learn
    runs = [(d, h.read_flat(d / "state.yaml")) for d in learn.all_run_dirs(r.main) if d != r.dir]
    number = next(g for g in PR_REF.match(culprit).groups() if g)
    by_url = culprit.startswith("http")

    def recorded(s: dict) -> list[str]:
        return [url.rstrip("/") for url in (s.get("pr"), s.get("forward_port_pr")) if url]

    found = [(d, s) for d, s in runs
             if any(url == culprit.rstrip("/") if by_url else url.endswith(f"/pull/{number}")
                    for url in recorded(s))]
    if not found:
        # A PR the run never recorded, such as one opened by hand: go by its branch.
        try:
            p = h.gh("pr", "view", culprit if by_url else number, "--json", "headRefName", cwd=r.main)
            branch = json.loads(p.stdout).get("headRefName") if p.returncode == 0 else ""
        except (OSError, ValueError):  # the gate's answer is already recorded: an unreadable PR is unmatched
            branch = ""
        found = [(d, s) for d, s in runs
                 if branch and not recorded(s) and branch in (s.get("branch"), s.get("forward_port_branch"))]
    return max(found, key=lambda pair: pair[1].get("started", ""))[0] if found else None


def record(h, r, culprit: str, layer: str) -> None:
    """Record the owner's `fix` on the culprit's run, once per Incident. The run is not reopened."""
    import learn
    done = r.state().get("escape_run")
    if done:
        print(f"ESCAPE already recorded on {done} for this Incident")
        return
    d = find_run(h, r, culprit)
    if d is None:
        note = f"no harness run delivered culprit {culprit}: no Escape recorded"
        r.journal("found", note)
        print(note)
        return
    key = h.read_flat(d / "state.yaml").get("ticket") or d.name
    if not any(e.get("incident") == r.key for e in learn.events(d)):
        event = {"kind": "fix", "text": f"Incident {r.key}: {incident_text(h, r)}", "layer": layer,
                 "at": h.now(), "incident": r.key}
        with (d / "owner-events.jsonl").open("a") as f:
            f.write(json.dumps(event) + "\n")
        with (d / "journal.md").open("a") as f:
            f.write(f"- {event['at']} **found** owner fix: {event['text']} (missed by {layer})\n")
        learn.write_scorecard(h, h.Run(key), d)
    r.set(escape_run=key)
    r.journal("found", f"culprit {culprit} was delivered by {key}: Escape recorded there")
    print(f"ESCAPE recorded on {key} (missed by {layer})")
