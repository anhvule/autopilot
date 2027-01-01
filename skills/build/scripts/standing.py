"""Where a ticket stands, in the owner's words: what happened, what one tap does, and what only their terminal can do.

`autopilot status --json` gives these to the Owner channel (ADR 0008), which has nothing else to show. A command here is
made of names the harness knows, never of words a run wrote: the owner is asked to paste it.
"""
from __future__ import annotations

import re

import approval
import core
import diagnosis
import forward_port
import ladder
import owner_token
import review_rounds
import stale_base
import verifier
import verifier_reviews

AGAIN = "harness verify {key}"
DISMISS = 'harness owner-token {key} dismiss {finding} --note "<why>" && harness verify {key} --dismiss {finding}'
FAILED = {"BUILD_FAIL": "The build failed", "TEST_FAIL": "The tests failed", "RUNTIME_BROKEN": "The app or server did not run",
          "ENV_FLAKY": "The environment failed"}
RETRY_CAP = re.compile(r"([A-Z_]+) (\d+) in a row(?:\. Last evidence: (.*))?")  # as `harness.write_needs_you` writes it


def waits(r: core.Run, state: core.State, rec: dict) -> dict:
    """What a run's owner wait says: `happened`, and `evidence` and `command` when there are any. {} for a wait on the hub.
    `rec` is the ticket's record in Autopilot's Ledger."""
    if state.waiting != "owner":
        return {}
    reason, evidence, command = state.waiting_reason, "", ""
    if cap := RETRY_CAP.fullmatch(reason):
        klass, count, evidence = cap.groups()
        reason = f"{FAILED.get(klass, 'The same step failed')} {count} times in a row ({klass}), so the run stopped"
    elif reason.startswith("Retry cap: "):  # `core.wait_ended`: another question was answered, and the cap was not
        reason = f"The run is still stopped at its Retry cap for {', '.join(state.waiting_cap)}"
    elif diagnosis.at_gate(state):
        reason = "The Diagnosis is ready, and the run waits for your go, redirect or stop"
    elif reason.startswith(core.RUN_CAP):
        reason = f"The run reached its run cap for {reason.removeprefix(core.RUN_CAP)}, so it was told to stop"
        if problem := owner_token.half_again(r, state, rec).get("problem"):
            reason += f". {problem}"
    elif forward_port.waits(state):
        reason, command = forward_port.happened(r), forward_port.by_hand(r)
    elif verifier.asks_about_it(state) and not reason.startswith(stale_base.WAIT):
        command = after_verifier(r.key, reason, _still_open(r, verifier.asked_findings(state)))
    return _filled(happened=reason, evidence=evidence, command=command)


def _still_open(r: core.Run, named: list[str]) -> list[str]:
    """Of several findings, those the owner has not answered yet. One needs no look into the store."""
    return named if len(named) < 2 else [f for f in named if f in verifier_reviews.open_ids(r.main, r.key)]


def after_verifier(key: str, said: str, findings: list[str]) -> str:
    """What the owner runs after the Verifier `said` this. With several findings it dismisses the first."""
    again = AGAIN.format(key=key)
    if findings:
        return DISMISS.format(key=key, finding=findings[0])
    return next((f"{approve} && {again}" for approve in (approval.COMMAND, f"harness approve-contract {key}") if approve in said), again)


def not_verified(key: str, found: dict | None, said: str, sent_back: bool = False) -> dict:
    """The same for a claim the Verifier did not pass: `found` is its Verification, or `said` its last line."""
    if not found:
        said = re.sub(r"^(FAIL|ERROR) ", "", said)
        return _filled(happened=f"The Verifier could not check the pull request: {said}", command=after_verifier(key, said, []))
    why = "; ".join(found["problems"])
    findings = [f["id"] for f in review_rounds.open_blocking(found.get("reviews") or [])]
    # What the run can fix needs nothing from the owner, unless a finding is wrong.
    command = after_verifier(key, why, findings) if findings or not sent_back else ""
    return _filled(happened=f"The Verifier did not pass the pull request{' and sent it back to the run' * sent_back}: {why}",
                   command=command)


def tap(state: core.State, verb: str, more: dict | None = None) -> str:
    """What a button does, for the wait it answers. `more` has the `cap` and `to` of a raise."""
    reason = state.waiting_reason
    if verb == owner_token.RAISE:
        return (f"The run goes on, and its token cap goes from {more['cap']:,} to {more['to']:,}. This works once for a run: "
                "at the new cap it is stopped again.")
    if verb == "another-round":
        return "The run gets one more review round. If that one leaves a P1 or P2 open, it asks again."
    if state.waiting_cap:
        return "The run goes on and may try one more time. If that fails too, it stops and asks again."
    if reason.startswith(core.RUN_CAP):
        return "The run goes on past this cap. Its other cap still holds."
    if ladder.asks(reason):
        return "This is your yes: the run does it once."
    if forward_port.waits(state):
        return "The run tries again. The tap resolves no conflict: do that first."
    if reason.startswith(stale_base.WAIT):
        return "The run looks at the base again. The tap settles no conflict: do that on the base first."
    if verifier.asked_findings(state):
        return "The run goes on, and the finding stays open: only the command dismisses it."
    if verifier.asks_about_it(state):
        return "The run goes on. The tap settles nothing with the Verifier: run the command first."
    return "The run goes on. The tap tells it no more than that."


def _filled(**fields) -> dict:
    return {name: owner_token.squash(value) for name, value in fields.items() if value}
