"""The verify index: which acceptance items hold on this build, and what the rest still owe.

`done`, the handoff check and the PR body all read it from here.
"""
from __future__ import annotations

import re

import api_calls
import core


def unquoted_waiver_ids(text: str) -> set[str]:
    """Waiver lines that name an item but do not quote the owner's words."""
    return {item for line in core.contract_section_lines(text, "waivers")
            for item, words in [core._waiver_line(line)] if item and not words}


def areas_usable(areas: list[str] | None, problems: list[str]) -> bool:
    if not areas:
        return False
    bad = ("unknown risk area", "cannot be combined", "names nothing", "more than one")
    return not any(any(token in problem for token in bad) for problem in problems)


def tagged_by_area(items: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for it in items:
        for area in it.get("areas", []):
            grouped.setdefault(area, []).append(it)
    return grouped


def tag_alignment_problems(areas: list[str], items: list[dict]) -> list[str]:
    grouped = tagged_by_area(items)
    if areas == ["none"]:
        return [f"`Risk areas: none` but {it['id']} is tagged risk:{area}"
                for area, group in grouped.items() for it in group]
    problems = []
    declared = [area for area in areas if area in core.RISK_AREAS]
    for area in declared:
        if area not in grouped:
            problems.append(f"{area}: no item tagged risk:{area}")
    declared_set = set(declared)
    for area, group in grouped.items():
        if area not in declared_set:
            ids = ", ".join(it["id"] for it in group)
            problems.append(f"{ids} tagged risk:{area}, which is not declared")
    return problems


def run_waivers(r: core.Run) -> dict[str, str]:
    c = r.contract()
    return core.contract_waivers(c["text"]) if c else {}


def waived_ids(r: core.Run) -> set[str]:
    items = core.parse_intent(r.dir / "intent.md")
    waivers = run_waivers(r)
    latest, _ = proofs_on_build(r)
    return {it["id"] for it in items if core.proof_is_waived(it, latest.get(it["id"]), waivers)}


def _outside_quotes(line: str) -> str:
    return re.sub(r'"[^"]*"', "", line)


def line_says_pass(line: str) -> bool:
    """`PASS` as a status word. The same word inside a quoted waiver does not count."""
    return re.search(r"\bPASS\b", _outside_quotes(line)) is not None


def area_covered(it: dict, proof: dict | None, area: str, waived: bool) -> bool:
    method = it["method"].split(":")[0]
    if method == "static" or (area == "transactions" and method != "tx"):
        return False
    if not proof:
        return False
    if proof["result"] == "pass":
        return True
    return proof["result"] == "not-verified" and waived


def coverage_problems(areas: list[str], items: list[dict], latest: dict, waivers: dict[str, str]) -> list[str]:
    if areas == ["none"]:
        return []
    grouped = tagged_by_area(items)
    problems = []
    for area in [a for a in areas if a in core.RISK_AREAS]:
        group = grouped.get(area) or []
        if not group:
            continue
        if any(area_covered(it, latest.get(it["id"]), area,
                            core.proof_is_waived(it, latest.get(it["id"]), waivers)) for it in group):
            continue
        if area == "transactions":
            detail = ", ".join(
                f"{it['id']} is {it['method'].split(':')[0]} "
                f"{(latest.get(it['id']) or {}).get('result', 'missing')}"
                for it in group)
            problems.append(f"transactions: needs a tx pass ({detail})")
        else:
            problems.append(f"{area}: needs a non-static pass on an item tagged risk:{area}")
    return problems


def declaration_problems(text: str, items: list[dict], latest: dict, waivers: dict[str, str]) -> list[str]:
    """Coverage for a present `Risk areas:` line. A missing line is `intent`'s failure, not done's."""
    areas, problems = core.listed_areas(text)
    if areas is None:
        return []
    if not areas_usable(areas, problems):
        return problems
    return (tag_alignment_problems(areas, items)
            + coverage_problems(areas, items, latest, waivers))


def proofs_on_build(r: core.Run) -> tuple[dict, dict]:
    """Latest device-result row and latest companion row for each item on this build.

    A companion is an e2e proof beside a device item. It does not replace that item's result.
    """
    build = r.build_id()
    latest, companions = {}, {}
    for p in core.proofs(r):
        if p.get("build") != build:
            continue
        if p.get("companion"):
            companions[p["item"]] = p
        else:
            latest[p["item"]] = p
    return latest, companions


def verify_problems(r: core.Run) -> tuple[list[str], list[str], list[dict]]:
    """(problems, lines of INDEX.md, item rows)."""
    intent_path = r.dir / "intent.md"
    items = core.parse_intent(intent_path)
    text = intent_path.read_text()
    c = r.contract()
    waivers = core.contract_waivers(c["text"]) if c else {}
    unquoted = unquoted_waiver_ids(c["text"]) if c else set()
    build = r.build_id()
    latest, companions = proofs_on_build(r)
    problems, rows = [], []
    if c and c["acceptance"] and len(c["acceptance"]) != len(items):
        problems.append(f"contract has {len(c['acceptance'])} acceptance items, intent.md has {len(items)}")
    for it in items:
        p = latest.get(it["id"])
        if not p:
            state = "MISSING"
            problems.append(f"{it['id']}: no proof on build {build[:12]}")
        elif p["result"] == "fail":
            state = "FAIL"
            problems.append(f"{it['id']}: proof failed ({p['note'] or p['evidence']})")
        elif p["result"] == "not-verified":
            if core.proof_is_waived(it, p, waivers):
                state = "WAIVED"
            else:
                state = f"not verified: {p['note']}"
                if it["id"] in unquoted:
                    problems.append(
                        f"{it['id']}: waiver under ## Waivers needs the owner's words in double quotes")
                elif it["risk"]:
                    problems.append(f"{it['id']}: a risk item not verified needs an owner waiver under ## Waivers")
        else:
            state = "PASS"
            why = api_calls.problem(p.get("calls")) if p["method"].split(":")[0] == "api" else ""
            if why:
                state = "FAIL"
                problems.append(f"{it['id']}: {why}")
            if it["risk"] and p["method"].split(":")[0] == "static":
                problems.append(f"{it['id']}: a risk item needs a non-static proof")
        rows.append({**it, "state": state, "proof": p})
    problems += declaration_problems(text, items, latest, waivers)
    lines = [f"# {r.key} — final state · by item", "", f"Build `{build[:12]}`", "",
             "| Item | Method | State | Evidence | What |", "|---|---|---|---|---|"]
    for row in rows:
        ev = (row["proof"] or {}).get("evidence", "")
        ran = (row["proof"] or {}).get("deployed")
        if ran:
            ev = f"{ev} · deployed {ran['log']}"
        comp = companions.get(row["id"])
        if comp:
            mark = f"companion {comp['result']}"
            ev = f"{ev} · {mark}" if ev else mark
        label = ""
        if row.get("areas"):
            label = " (" + ", ".join(f"risk:{area}" for area in row["areas"]) + ")"
        lines.append(f"| {row['id']}{label} | {row['method']} | {row['state']} | {ev} | {row['text']} |")
    return problems, lines, rows
