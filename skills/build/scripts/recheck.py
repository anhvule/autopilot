"""The done gates the Verifier decides again: the test count, `[done] extra` and the adapter's own (ADR 0007).

Each answer comes from the PR head, the commit where it left the base, and the PR. What a ticket may remove or
break comes from a contract the run cannot change: one committed on the base, or the copy the owner approved.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

import core
import known_red
import replay
import suite_count
import verification

PASS, FAIL, ATTESTED = replay.PASS, replay.FAIL, replay.ATTESTED
NOT_ON_BASE = "the command did not run on the base, tried twice"  # what follows it quotes the command's output


@dataclass
class Evidence:
    """What a gate may be decided from. `seen` holds what each gate's `look` found: gate → tree → value."""
    key: str
    head: str
    fork: str
    body: str
    contracts: list[str]
    claimed_contract: str = ""  # the run's own copy. It never decides; it only explains a failure
    seen: dict = field(default_factory=dict)

    def declared(self, section: str) -> set[str]:
        return {line for text in self.contracts for line in core.contract_section_lines(text, section)}

    def hint(self, section: str) -> str:
        """Said when only the run's own copy of the contract declares something."""
        if set(core.contract_section_lines(self.claimed_contract, section)) <= self.declared(section):
            return ""
        return (f". Only the run's copy of the contract declares it under `## {section.capitalize()}`: the owner approves "
                f"a contract with `harness approve-contract {self.key}`, outside the run")


def contracts(main: Path, key: str, base_sha: str) -> list[str]:
    """The ticket contracts the run cannot change: the approved copy, and the one on the base."""
    shown = core.git_run(main, "show", f"{base_sha}:tickets/{key}.md")
    return [text for text in (verification.approved_contract(main, key), "" if shown.returncode else shown.stdout) if text]


def owner_contracts(r: core.Run) -> list[str]:
    """The same for a live run, before there is a PR head: the base is the remote's branch."""
    return contracts(r.main, r.key, f"{r.config['repo']['remote']}/{r.state().base}")


def claimed_contract(claimed: core.Run) -> str:
    try:
        return Path(claimed.state().contract or claimed.dir / "contract.md").read_text()
    except (OSError, ValueError):
        return ""


# ---------------------------------------------------------------- check commands

def serve(c: core.Run, ad, cmd: str, servers: replay.Servers) -> str:
    """Start what this check command calls, on the tree `c` is at. Why it cannot run, or ''."""
    needs = core.server_slots(cmd)
    if not needs:
        return ""
    try:
        why = servers.problem(c.config, ad.check_method(c))
    except (core.Fail, core.Usage) as e:
        why = str(e)
    unset = [slot.token for slot in needs if not c.state().saved(slot.key)]
    return why or (f"it needs {', '.join(unset)}, and no server the Verifier can start here has one" if unset else "")


def run(c: core.Run, ad, name: str, root: Path, servers: replay.Servers, log: Path) -> dict:
    """One check command on the tree at `root`: `core.run_command`'s result, or only `why` when it could not run."""
    raw = c.config["commands"][name].strip().replace("{files}", "")
    why = serve(c, ad, raw, servers)
    if why:
        return {"why": why}
    regex = c.config["commands"].get("tests_ran_regex", "") if name == "test" else ""
    redact = core.adapter_redact(ad, c)
    res = core.run_command(core.expand(raw, c), root, log, regex, ad.count_tests, redact=redact)
    text = log.read_text()
    res["signature"] = known_red.failure_signature(text, root, known_red.test_namer(ad))
    if name == "test" and regex:
        res["base_count"] = suite_count.on_base(res, regex, text)
    return res


def base_checks(c: core.Run, ad, names: list[str], root: Path, servers: replay.Servers) -> dict[str, dict]:
    """The named checks where the PR head left the base. The tests run once more when the first try gave no count.

    A typecheck comes before the tests, because an Xcode test command runs what the typecheck built.
    """
    def log(name: str) -> Path:
        return c.dir / "logs" / f"{name}.log"

    commands = c.config["commands"]
    order = [name for name in ("typecheck", "lint", "test") if (commands.get(name) or "").strip()
             and (name in names or (name == "typecheck" and "test" in names))]
    ran = {name: run(c, ad, name, root, servers, log(f"{name}-base")) for name in order}
    if countable(c.config) and "exit" in ran.get("test", {}) and ran["test"]["base_count"] is None:
        ran["test"] = again = run(c, ad, "test", root, servers, log("test-base-again"))
        if again.get("base_count") is None and "exit" in again:
            again.setdefault("did_not_run", core.first_error_line(log("test-base-again").read_text(),
                                                                  again.get("why") or f"exit {again['raw_exit']}"))
    return ran


def countable(config: dict) -> bool:
    return bool((config["commands"].get("test") or "").strip() and (config["commands"].get("tests_ran_regex") or "").strip())


def count(config: dict, ev: Evidence, head: dict, base: dict) -> tuple[dict, list[str]]:
    """The I6 row and its problems, from the two results of the base's test command."""
    row = {"head": suite_count.usable(head.get("tests_ran")), "base": base.get("base_count")}
    if not countable(config):
        return row, ["the tests cannot be counted: the base's config needs `test` and `tests_ran_regex`"]
    if row["head"] is None:  # the check itself failed, and says why
        return row, []
    if row["base"] is None:
        said = f"{NOT_ON_BASE}: {base['did_not_run']} → {base['log']}" if base.get("did_not_run") else base.get("why")
        return row, [f"the tests cannot be counted on the base ({ev.fork[:12]}): {said or 'its command printed no count'}"]
    found = [suite_count.drop_problem(row["head"], row["base"], suite_count.declared(text)[0])
             for text in ev.contracts or [""]]
    if "" in found:  # one contract covers the whole drop; two of them never add up
        return row, []
    return row, [found[0] + ev.hint(suite_count.SECTION)]


def extra(c: core.Run, ad, root: Path) -> tuple[list[dict], list[str]]:
    """The base's `[done] extra` commands on the PR head, run as `done` runs them."""
    redact, rows = core.adapter_redact(ad, c), []
    for n, cmd in enumerate(c.config["done"].get("extra", []), 1):
        log = c.dir / "logs" / f"extra-{n}.log"
        res = core.run_command(cmd, root, log, redact=redact)
        rows.append({"cmd": redact(cmd) if redact else cmd, "exit": res["exit"], "log": str(log),
                     "result": FAIL if res["exit"] else PASS})
    return rows, [f"[done] extra `{row['cmd']}` exited {row['exit']} on the PR head" for row in rows if row["exit"]]


# ---------------------------------------------------------------- the adapter's gates

def look(c: core.Run, ad, ev: Evidence, tree: str, servers: replay.Servers) -> None:
    """Let each gate that needs a running tree see this one ('head' or 'base'). A failure to look is kept."""
    def start(method: str) -> None:
        why = servers.problem(c.config, method)
        if why:
            raise core.Fail(why)

    for gate in ad.gates:
        if gate.look:
            try:
                ev.seen.setdefault(gate.name, {})[tree] = gate.look(c, start)
            except (core.Fail, core.Usage) as e:
                ev.seen.setdefault(gate.name, {})[tree] = e


def adapter_gates(claimed: core.Run | None, c: core.Run, ad, ev: Evidence, again: bool = True) -> tuple[list[dict], list[str]]:
    """A row for each adapter gate that applies to this PR, and the problems.

    CI has no run folder (`claimed` None), so it leaves out a gate about the run's own record. The Verifier decides
    only those (`again` False) when it takes the others from CI. `refuted` marks a gate the run passed and that fails
    here, but not one that could not be decided, or that fails only because the owner has not approved the contract.
    """
    rows, problems = [], []
    for gate in ad.gates:
        if gate.stays or (gate.attest and claimed is None) or (gate.again and not again):
            continue
        refuted = False
        try:
            for seen in ev.seen.get(gate.name, {}).values():
                if isinstance(seen, Exception):
                    raise seen
            found = gate.again(c, ev) if gate.again else gate.attest(claimed, ev)
            refuted = bool(found) and not (gate.again and ev.claimed_contract and not gate.again(
                c, replace(ev, contracts=[*ev.contracts, ev.claimed_contract])))
        except (core.Fail, core.Usage, OSError, ValueError, TypeError, AttributeError) as e:  # a run may write the record
            found = [str(e)]
        if found is None:  # nothing in this PR for the gate to judge
            continue
        result = FAIL if found else PASS if gate.again else ATTESTED
        rows.append({"gate": gate.name, "result": result,
                     "why": "; ".join(found) or ("only the run has the record" if result == ATTESTED else ""),
                     **({"refuted": True} if refuted else {})})
        problems += [f"{gate.name}: {problem}" for problem in found]
    return rows, problems
