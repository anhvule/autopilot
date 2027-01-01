"""The Owner token: what an owner verb must carry to be accepted (ADR 0007).

The owner mints one with `harness owner-token`, from a terminal that is not the run's, by a tap in Tower, or by an
answer that reaches `autopilot answer` (ADR 0008). It holds one verb on one ticket and everything the owner said with
it: the words, the item, the base. The run may then apply the verb, and only as the token says. It works once, for 15
minutes. A tap and `autopilot answer` apply it at once, through `answer` here, and no other command can use theirs.

It stops a fallible run. A process that runs as the owner can still read the key and sign one (ADR 0007).
"""
from __future__ import annotations

import contextlib
import hashlib
import re
import shlex
import subprocess
import sys
from pathlib import Path

import app_notes
import approval
import core
import diagnosis
import flaky
import forward_port
import owner_fix
import questions
import review_rounds
import session
import verification
import verifier_reviews

GATE = diagnosis.ANSWERS
WAIVE, ACCEPT, CLEAR, LANE, DISMISS, NOTES = "waive", "accept-retry-pass", "clear", "lane", "dismiss", "app-notes"
ANSWER = "answer"  # a question of the clarify file
PORT = "forward-port"  # nothing to port, or bring it to the base
RAISE = "raise"  # half as much again at a token cap, once per run
VERBS = (*GATE, "another-round", "fix", "device-result", WAIVE, ACCEPT, CLEAR, LANE, DISMISS, NOTES, ANSWER, PORT, RAISE)
# How each verb is applied once its token exists.
APPLY = {CLEAR: "harness wait {key} clear", LANE: "harness lane {key} --touches <categories>",
         DISMISS: "harness verify {key} --dismiss {finding}", ANSWER: "harness clarify {key} answer {subject}"}
USAGE = {
    "fix": '"<the report>" --layer <layer>', "device-result": '<item> pass|fail --note "<what you saw>"',
    WAIVE: '<item> "<their words>"', ACCEPT: '"<the command>" --build <build> --note "<their words>"',
    CLEAR: '["<their words>"]', RAISE: '["<their words>"]', LANE: 'quick "<their words>"', DISMISS: '<finding> --note "<why>"',
    ANSWER: '<Qn> "<their words>"', PORT: '|'.join(forward_port.CHOICES) + ' "<their words>"',
}
# A second token for the same ones of these replaces the first. `at_once` is one that `answer` made for its own command.
SUBJECT = ("item", "finding", "row", "at_once")
SAFE_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")  # a ticket id that names a run folder and nothing outside it


def squash(text) -> str:
    return " ".join(str(text or "").split())


def command(key: str, verb: str, usage: str = "") -> str:
    """The line the owner types to mint this token."""
    return f"harness owner-token {key} {verb} {usage or USAGE.get(verb, chr(34) + '<their words>' + chr(34))}"


def question_command(key: str, qid: str) -> str:
    return command(key, ANSWER, f'{qid} "<their words>"')


def said(verb: str, text, note: str | None = "", **options) -> dict:
    """What a command line says about a verb. The same shape for the token and for the command that applies it."""
    text = list(text or [])
    out = {name: squash(value) for name, value in options.items()}
    if verb in ("device-result", WAIVE, DISMISS, ANSWER):
        out["finding" if verb == DISMISS else "item"] = text.pop(0) if text else ""
    if verb in ("device-result", LANE):
        out["result" if verb == "device-result" else "lane"] = text.pop(0) if text else ""
    if verb == PORT:
        out["choice"] = text.pop(0) if text else ""
    if verb == ACCEPT:
        out["cmd"], text = squash(" ".join(text)), []
    if verb in ("device-result", ACCEPT, DISMISS):
        if text:
            raise core.Usage(f"unexpected {' '.join(text)!r}: the words go in --note")
        text = [note or ""]
    elif note:
        raise core.Usage("--note is for device-result and accept-retry-pass")
    out["words"] = squash(" ".join(text))
    return {name: value for name, value in out.items() if value}


# ---------------------------------------------------------------- the question a token answers

def question(state: core.State, verb: str) -> str:
    """A mark for what the run asks now, so that an answer never settles a later question. '' when nothing is asked."""
    if verb == "another-round":
        asked = [state.saved(k) for k in (core.State.review_cap_head, core.State.review_cap_round, core.State.review_extra)]
        return hashlib.sha256("\0".join(asked).encode()).hexdigest()[:12] if asked[0] else ""
    if verb == PORT and not forward_port.asks(state):
        return ""
    if verb == RAISE:  # its own mark: the other answer to the same wait is a clear
        return hashlib.sha256(f"{wait_mark(state)}\0{RAISE}".encode()).hexdigest()[:12] if at_token_cap(state) else ""
    return wait_mark(state) if owner_asked(state) else ""


def wait_mark(state: core.State) -> str:
    """A mark for whatever the run waits on, the hub too. '' when it waits on nothing."""
    asked = [state.saved(k) for k in (core.State.waiting_reason, core.State.waiting_since, core.State.waiting_cap)]
    return hashlib.sha256("\0".join(asked).encode()).hexdigest()[:12] if state.waiting or state.waiting_cap else ""


def owner_asked(state: core.State) -> bool:
    """Whether clearing this run's wait would answer for the owner."""
    return state.waiting == "owner" or bool(state.waiting_cap)


def at_token_cap(state: core.State) -> bool:
    return state.waiting == "owner" and state.waiting_reason == core.TOKEN_CAP


def half_again(r: core.Run, state: core.State, rec: dict) -> dict:
    """What RAISE does for a run that waits at its token cap: `cap`, where it was stopped, and `to`. With `problem`, why
    it is refused. {} at any other wait. `rec` is the ticket's record in Autopilot's Ledger."""
    cap = (rec.get("capped") or {}).get("tokens")
    if not cap or not at_token_cap(state):
        return {}
    to, problem = round(cap * 1.5), ""
    used, own = (rec.get("usage") or {}).get("tokens", 0), (rec.get("extended") or {}).get("tokens", 0)
    extend = f"`autopilot extend {r.key} --tokens <n>` gives it a number of your own"
    if verification.raised_cap(r.main, r.key, state.started):
        problem = f"Its token cap was raised by half already, which works once for a run: {extend}"
    elif own > cap:
        problem = f"You raised its token cap to {own:,} already: clear the wait, and it goes on"
    elif used >= to:
        problem = f"It has used {used:,} tokens, so a cap of {to:,} would stop it again at once: {extend}"
    return {"cap": cap, "to": to, **({"problem": problem} if problem else {})}


def can_raise(r: core.Run) -> dict:
    """`half_again` for this run now. core.Fail with the reason when it is refused."""
    try:
        found = half_again(r, r.state(), core.autopilot_record(r.main, r.key))
    except ValueError as e:
        raise core.Fail(str(e)) from e
    if not found:
        raise core.Fail(f"{r.key} does not wait at a token cap that Autopilot stopped it at")
    if "problem" in found:
        raise core.Fail(found["problem"])
    return found


def gate_question(r: core.Run) -> str:
    """A mark for the Diagnosis the owner is asked about now, for go, redirect or stop. '' when the gate does not wait,
    or when `result.json` does not say what the Diagnosis says: the owner would answer what they have not read."""
    state, shown = r.state(), diagnosis.saved_result(r)
    if not diagnosis.at_gate(state) or not shown.get("verdict") or shown != diagnosis.result(r):
        return ""
    return hashlib.sha256(f"{wait_mark(state)}\0{diagnosis.fingerprint(r)}".encode()).hexdigest()[:12]


def tappable(state: core.State) -> tuple[str, str]:
    """(verb, button) when one tap can answer what the run waits for, or ('', '')."""
    if state.waiting != "owner":
        return "", ""
    if state.waiting_reason.startswith(review_rounds.CAP_REASON):
        open_cap = state.review_cap_head and not state.review_extra
        return ("another-round", "Allow one more round") if open_cap else ("", "")
    if state.kind == diagnosis.KIND and state.gate not in ("go", "stop"):
        return "", ""  # the diagnosis gate takes go, redirect or stop, in the owner's words
    if forward_port.asks(state):
        return "", ""  # one tap cannot say which of the two
    return CLEAR, "Allow one more try" if state.waiting_cap else "Clear the wait"


def waiting_run(key: str, rec: dict, repos: dict) -> tuple[core.Run | None, core.State]:
    """The run behind a ticket in Autopilot's Ledger, and its state. (None, an empty state) when either cannot be read.

    `rec` is the ticket's record there, and `repos` the `[repos]` of Autopilot's config.
    """
    path = Path((repos.get(rec.get("repo", "")) or {}).get("path") or "").expanduser()
    try:
        if SAFE_KEY.match(key) and path.is_absolute() and (path / "task" / key / "state.yaml").exists():
            run = core.Run(key, path)
            return run, run.state()
    except (core.Fail, core.Usage, OSError, ValueError):  # a repo or run folder that is gone, closed or no text
        pass
    return None, core.State()


def open_question(key: str, rec: dict, repos: dict) -> dict:
    """What one tap can answer for a blocked ticket: {"mark", "verb", "label"}, or {}. Tower and Autopilot both ask here.

    The mark ties the answer to that question. There is none when the run asks something newer than the ticket's
    `detail` says: the owner would answer what they have not read. A blocking question takes more than a tap: see
    `blocking_question`.
    """
    _, state, asked = told(key, rec, repos)
    verb, label = tappable(state) if not asked else ("", "")
    return {"mark": question(state, verb), "verb": verb, "label": label} if verb else {}


def cap_questions(key: str, rec: dict, repos: dict) -> list[dict]:
    """At a token cap, each thing one tap can do: the `open_question`, and RAISE while it can be used, with its `cap` and
    `to`. [] at any other wait."""
    r, state, _ = told(key, rec, repos)
    first = open_question(key, rec, repos)
    if not first or not at_token_cap(state):
        return []
    more = half_again(r, state, rec)
    if not more or "problem" in more:
        return [first]
    return [first, {"mark": question(state, RAISE), "verb": RAISE, "label": "Give it half as much again", **more}]


def told(key: str, rec: dict, repos: dict) -> tuple[core.Run | None, core.State, dict]:
    """(a blocked ticket's run, what it waits on, the blocking question that is). All empty when the ticket's `detail` says
    something else, or a file of the run cannot be read."""
    r, state = waiting_run(key, rec, repos) if rec.get("status") == "blocked" else (None, core.State())
    try:
        if r and state.waiting_reason and state.waiting_reason in (rec.get("detail") or ""):
            return r, state, questions.asked(r)
    except (OSError, ValueError):
        pass
    return None, core.State(), {}


def blocking_question(key: str, rec: dict, repos: dict) -> dict:
    """The blocking question a blocked ticket waits on the owner with: {"mark", "id", "text", "choices"}, or {}.

    The first choice is an earlier answer of the owner when there is one, with `owner_said`: where they said it. The
    choice about a Forward-port is one too, with PORT as its id and what each choice `means`.
    """
    r, state, q = told(key, rec, repos)
    if r and forward_port.asks(state):
        return {"mark": question(state, PORT), "id": PORT, "text": state.waiting_reason, "choices": forward_port.choices(r)}
    if not q:
        return {}
    choices = questions.choices(q)
    return {"mark": questions.mark(q), "id": q["id"], "text": q.get("context", ""), **({"choices": choices} if choices else {})}


# ---------------------------------------------------------------- answering at once

CLOSED = "already answered or no longer open"
QUESTION_HELP = "only for `autopilot answer` and a tap in Tower, which add it themselves: the one question to settle"
LATE = 3  # what a verb exits with when its question is gone, as for any other wait


class Closed(core.Fail):
    """Too late: the question was answered, or the run asks something else by now."""


def _check_asked(r: core.Run, verb: str, mark: str) -> None:
    """Raise Closed when the run does not ask the question with this mark any more."""
    state = r.state()
    if question(state, verb) != mark:
        raise Closed(f"too late, so nothing was changed: {r.key} now waits on {state.waiting}: {state.waiting_reason}"
                     if state.waiting else f"too late, so nothing was changed: {CLOSED}")


@contextlib.contextmanager
def still_asked(r: core.Run, verb: str, mark: str, at_once: bool = False):
    """Settle the question with this mark in the block, or raise Closed when the run does not ask it any more.

    The state is held from the check to the write, so no question can come between them and be settled unseen. For the
    same reason a question that is gone at the end was settled here: `at_once` tells `answer` so, whatever fails next.
    """
    settled = False
    try:
        with r.hold():
            _check_asked(r, verb, mark)
            try:
                yield
            finally:
                settled = bool(mark) and question(r.state(), verb) != mark
    finally:
        if settled and at_once:
            print(_settled(mark), flush=True)
        for token in verification.live_tokens(r.main, r.key, verb) if settled else ():
            if token["details"].get("question") == mark:  # the owner's other answer to it has nothing left to settle
                verification.spend(r.main, token)


def _settled(mark: str) -> str:
    return f"SETTLED {mark}"


def answer(r: core.Run, verb: str, mark: str, words: str, by: str, harness: Path, run=subprocess.run) -> str:
    """Give the owner's answer to the question with this mark: mint its token and apply the verb. Says what that did.

    Raises Closed when that question is not open, core.Fail when the verb was refused, and TimeoutError when another
    answer to this ticket does not end. No token is left then.
    It asks the run and not the Ledger: a pass that has not caught up does not make an answer to an open question wrong.
    """
    def is_open() -> bool:
        state = r.state()
        return verb in (tappable(state)[0], RAISE) and question(state, verb) == mark

    with verification.one_answer(r.main, r.key):
        if not is_open():
            raise Closed(CLOSED)
        token = mint(r, verb, {"words": words, "question": mark, "at_once": True}, by)
        command = ["wait", r.key, "clear"] if verb == CLEAR else ["owner", r.key, verb]
        try:
            p = run([sys.executable, str(harness), *command, "--question", mark], cwd=r.main, capture_output=True, text=True)
        finally:
            verification.spend(r.main, token)  # the answer is over, so nothing may use its token later
        if _settled(mark) not in (p.stdout or "").splitlines():  # only that says what became of this question
            if not is_open():
                raise Closed(CLOSED)
            raise core.Fail((p.stdout or p.stderr or "").strip())
    did = {"another-round": "one more round allowed", CLEAR: "wait cleared"}.get(verb) or (
        f"token cap raised to {token['details']['to']:,}, and the wait cleared")
    if p.returncode:
        did += f", but its command failed after that: {((p.stderr or '').strip() or f'exit {p.returncode}').splitlines()[-1]}"
    return did


def answer_gate(r: core.Run, verb: str, mark: str, words: str, by: str, harness: Path, run=subprocess.run) -> str:
    """The same for the Diagnosis gate: go, redirect or stop, on the Diagnosis with this mark (`gate_question`)."""
    with verification.one_answer(r.main, r.key):
        if gate_question(r) != mark:
            raise Closed(CLOSED)
        token = mint(r, verb, {"words": words, "gate": mark, "at_once": True}, by)
        try:
            p = run([sys.executable, str(harness), "owner", r.key, verb, "--diagnosis", mark], cwd=r.main,
                    capture_output=True, text=True)
        finally:
            verification.spend(r.main, token)
        # The state says it, not the exit code: a go that then waits for a release branch is recorded, and exits 3.
        if gate_question(r) == mark or r.state().gate != verb:
            if p.returncode == LATE:
                raise Closed(CLOSED)
            raise core.Fail((p.stdout or p.stderr or "").strip())
        for old in [token for name in GATE for token in verification.live_tokens(r.main, r.key, name)]:
            verification.spend(r.main, old)  # an answer from the terminal nobody applied yet: this one is newer
    more = [line for line in p.stdout.splitlines() if line.startswith(("STILL OPEN", "BLOCKED"))]
    return " · ".join([f"{verb} recorded", *more])


def answer_question(r: core.Run, mark: str, words: str, by: str, harness: Path, run=subprocess.run) -> str:
    """The same for the blocking question with this mark: the owner's choice or words close it."""
    with verification.one_answer(r.main, r.key):
        q = questions.asked(r)
        if not q or questions.mark(q) != mark:
            raise Closed(CLOSED)
        _apply(r, ANSWER, {"item": q["id"], "words": squash(words), "asked": mark}, by,
               [str(harness), "clarify", r.key, ANSWER, q["id"], "--question", mark], run)
    return f"{q['id']} answered: {squash(words)}"


def answer_port(r: core.Run, mark: str, choice: int, words: str, by: str, harness: Path, run=subprocess.run) -> str:
    """The same for the choice about the Forward-port: the number of one of its choices, from 1, and the owner's words."""
    with verification.one_answer(r.main, r.key):
        if question(r.state(), PORT) != mark:
            raise Closed(CLOSED)
        text, chosen = forward_port.choices(r)[choice - 1]["text"], forward_port.CHOICES[choice - 1]
        _apply(r, PORT, {"choice": chosen, "words": squash(words) or text, "question": mark}, by,
               [str(harness), "owner", r.key, PORT, chosen, "--question", mark], run)
    return f"Forward-port: the owner chose: {text[0].lower()}{text[1:]}"


def _apply(r: core.Run, verb: str, details: dict, by: str, command: list[str], run) -> None:
    """Mint the token of an answer and run the one command that uses it. No token is left, whatever came of it."""
    token = mint(r, verb, {**details, "via": by, "at_once": True}, by)
    try:
        p = run([sys.executable, *command], cwd=r.main, capture_output=True, text=True)
    finally:
        verification.spend(r.main, token)
    if p.returncode == LATE:
        raise Closed(CLOSED)
    if p.returncode:
        raise core.Fail((p.stdout or p.stderr or "").strip())


# ---------------------------------------------------------------- minting

def mint(r: core.Run, verb: str, details: dict, by: str) -> dict:
    """Store a token after checking that it says all the verb needs. It replaces an unused one about the same thing."""
    details = {**details, **_bound(r, verb, details)}
    if details.get("gate") and gate_question(r) != details["gate"]:  # after `_bound`, which read the Diagnosis too
        raise Closed(CLOSED)
    replaced = GATE if verb in GATE else (verb,)  # a `stop` takes back an unused `go`
    for old in [token for name in replaced for token in verification.live_tokens(r.main, r.key, name)]:
        if all(old["details"].get(k) == details.get(k) for k in SUBJECT):
            verification.spend(r.main, old)
    return verification.add_token(r.main, r.key, verb, details, by)


def _bound(r: core.Run, verb: str, d: dict) -> dict:
    """What else the token fixes, read from the run now. Refuses a token that could not be used."""
    state, words = r.state(), d.get("words", "")
    if verb not in (CLEAR, RAISE) and not words and not (verb == "device-result" and d.get("result") == "pass"):
        raise core.Usage(f"{verb} needs the owner's words: {command(r.key, verb)}")
    if verb == "go":
        text, verdict, _ = diagnosis.read(r)
        builds = diagnosis.builds(verdict, verb)
        if d.get("base") and not builds:
            raise core.Usage("--base goes with a `go` that builds")
        return {"read": diagnosis.fingerprint(r), "question": wait_mark(state),
                **({"base": d.get("base") or diagnosis.proposed_base(text)} if builds else {})}
    if d.get("base"):
        raise core.Usage("--base goes with a `go` that builds")
    if verb == "redirect":
        return {"question": wait_mark(state)}
    if verb == "fix" and not d.get("layer"):
        raise core.Usage(f"a fix is an escape: {command(r.key, verb)}")
    if verb == "fix":
        return owner_fix.pin(r)
    if verb == ANSWER:
        q = questions.find(r, d.get("item", ""))
        if not q:
            raise core.Usage(f"{r.key} has asked no {d.get('item') or 'question without an id'}: {command(r.key, verb)}")
        if d.get("asked", questions.mark(q)) != questions.mark(q):
            raise Closed(CLOSED)
        return {"asked": questions.mark(q)}
    if verb == CLEAR and (q := questions.asked(r)):
        raise core.Usage(f"{r.key} asks a question, and a clear does not answer it: {question_command(r.key, q['id'])}")
    if verb == PORT and d.get("choice") not in forward_port.CHOICES:
        raise core.Usage(command(r.key, verb))
    if verb == CLEAR and forward_port.asks(state):
        raise core.Usage(f"{r.key} waits for a choice, and a clear does not make it: {command(r.key, PORT)}")
    if verb in ("another-round", CLEAR, PORT):
        asked = question(state, verb)
        if d.get("question", asked) != asked:  # an answer to one question, and the run has asked another since
            raise Closed(CLOSED)
        if verb == PORT:  # also with nothing asked: the owner may change their choice
            if why := forward_port.choice_problem(state, d["choice"]):
                raise core.Usage(f"{r.key}: {why}")
            return {"question": asked}
        if not asked:
            raise core.Usage("no review round is waiting on the owner" if verb == "another-round" else
                             f"{r.key} is not waiting on the owner")
        return {"question": asked}
    if verb == RAISE:
        asked = question(state, verb)
        if d.get("question", asked) != asked:
            raise Closed(CLOSED)
        return {"question": asked, **can_raise(r)}
    if verb == "device-result" and d.get("result") not in ("pass", "fail"):
        raise core.Usage(command(r.key, verb))
    if verb == LANE:
        if d.get("lane") != "quick" or state.lane != "full":
            raise core.Usage(f"a token lowers a full Lane to quick: {command(r.key, verb)}. "
                             f"The Lane is {state.lane or 'not decided'}")
        return {}
    if verb == DISMISS:
        verifier_reviews.open_finding(r.main, r.key, d.get("finding", ""))
    if verb == WAIVE:
        return {"what": waivable(r, d.get("item", ""))}
    if verb == NOTES:
        return {"notes": app_notes.mark(app_notes.proposal(r))}
    if verb == ACCEPT:
        return {"row": str(flaky.nameless_row(r.dir, d.get("cmd", ""), d.get("build", "")))}
    return {}


def waivable(r: core.Run, item: str) -> str:
    """The text of an item the owner may waive."""
    found = next((it for it in core.parse_intent(r.dir / "intent.md") if it["id"] == item), None)
    if not found:
        raise core.Usage(f"{item or 'a Waiver without an item'} is not an acceptance item of {r.key}")
    if not found["risk"]:
        raise core.Usage(f"{item} is not a risk item, so it needs no Waiver")
    return squash(found["text"])


# ---------------------------------------------------------------- using one

@contextlib.contextmanager
def use(r: core.Run, verb: str, given: dict | None = None, now: dict | None = None, at_once: bool = False):
    """Run one owner verb on the owner's token, and give what the token says.

    `given` is what the caller typed: anything the token does not say is refused. `now` is what must not have
    changed since the token was minted. A verb that is refused leaves the token unused, unless its question is gone.
    The command `answer` runs says `at_once`: it uses the token made for it, and no other command does.
    """
    given, why = {k: squash(v) for k, v in (given or {}).items() if squash(v)}, ""
    for token in verification.live_tokens(r.main, r.key, verb):
        details = token["details"]
        if bool(details.get("at_once")) != at_once:
            continue
        wrong = [k for k, v in given.items() if details.get(k) != v]
        stale = [k for k, v in (now or {}).items() if details.get(k) != v]
        if not wrong and not stale and verification.spend(r.main, token):
            break
        why = why or (f"the token says {_shown(wrong[0], details)}, not {_shown(wrong[0], given)}. Leave it out, and "
                      "the token's own is used" if wrong else
                      "what the owner answered has changed since the token was minted" if stale else "")
    else:
        if asked := (now or {}).get("question"):
            _check_asked(r, verb, asked)  # another answer settled it, and used this token up
        why = why or "it comes from the owner's own terminal, a tap in Tower or `autopilot answer`"
        raise core.Fail(f"`{verb}` on {r.key} needs an Owner token: {why}. The owner runs `{command(r.key, verb)}`")
    try:
        yield details
    except Closed:
        raise
    except (core.Fail, core.Usage):
        verification.unspend(r.main, token)
        raise


def cmd_raise(a) -> int:
    """`owner <T> raise`: keep the cap the token says, and end the wait at the old one. The next pass puts it in the Ledger."""
    r = core.Run(a.key).require()
    at_once = a.question is not None
    if not at_once:
        can_raise(r)  # before the token is asked for: the reason says more
    mark = a.question if at_once else question(r.state(), RAISE)
    with use(r, RAISE, said(RAISE, a.text, a.note), {"question": mark}, at_once) as token:
        with still_asked(r, RAISE, mark, at_once):
            can_raise(r)
            state, words = r.state(), token.get("words", "")
            verification.raise_cap(r.main, r.key, state.started, token["to"])  # first, so no crash loses it
            r.set(**core.wait_ended(state))
            r.journal("resumed", f"token cap raised from {token['cap']:,} to {token['to']:,}" + (f". Owner: {words}" if words else ""))
    core.ask_next(r)
    print(f"RAISED {r.key}: token cap {token['to']:,}, was {token['cap']:,}")
    return 0


def _shown(name: str, details: dict) -> str:
    return f"{name} {details[name]!r}" if details.get(name) else f"no {name}"


def cmd_owner_token(a) -> int:
    import learn  # it reads this module
    r = learn.run_dir(a.key)[0]
    inside = session.inside_run(r)
    if inside:
        raise core.Fail(f"the run cannot answer for the owner: {inside}. The owner runs `harness owner-token {r.key} "
                        f"{a.verb} …` from their own terminal")
    token = mint(r, a.verb, said(a.verb, a.text, a.note, base=a.base, layer=a.layer, build=a.build), "owner")
    details = token["details"]
    if a.verb in (CLEAR, RAISE) or a.verb == PORT and details["question"]:
        print(f"ASKED {approval.shown(r.state().waiting_reason)}")
    if a.verb == ANSWER:
        print(f"ASKED {approval.shown(core.question_wait(questions.find(r, details['item'])))}")
    print(f"OWNER TOKEN {r.key} {a.verb}, once, for 15 minutes:")
    for name, value in details.items():
        if name not in ("read", "question", "asked", "row", "notes"):
            print(f"  {name}: {approval.shown(f'{value:,}' if isinstance(value, int | float) else value)}")
    if a.verb == NOTES:
        print(f"  it adds to {core.APP_NOTES}:\n" + "\n".join(app_notes.shown(app_notes.proposed(r))))
    apply = APPLY.get(a.verb, "harness owner {key} {verb} {subject}").format(
        key=r.key, verb=a.verb, finding=details.get("finding", ""), subject=_subject(a.verb, details)).strip()
    print(f"Tell the run to go on, or apply it yourself: {approval.shown(apply)}" if a.verb != DISMISS else
          f"Now run: {apply}")
    return 0


def _subject(verb: str, d: dict) -> str:
    if verb == ACCEPT:
        return f"{shlex.quote(d['cmd'])} --build {d['build']}"
    return " ".join(d[k] for k in ("item", "result", "choice") if d.get(k))


def register(sub) -> None:
    import learn  # it reads this module
    s = sub.add_parser("owner-token", help="outside the run: let one owner verb be applied once, with your words")
    s.add_argument("key", help="run key: the ticket id, or adhoc-<slug>")
    s.add_argument("verb", choices=VERBS)
    s.add_argument("text", nargs="*", help="your words, after the item, finding or command where the verb has one")
    s.add_argument("--note", help="your words, for device-result, accept-retry-pass and dismiss")
    s.add_argument("--base", choices=diagnosis.hotfix.BASES, help="for go: the base, when not the one the Diagnosis proposes")
    s.add_argument("--layer", choices=learn.LAYERS, help="for fix and a failed device-result: what should have caught it")
    s.add_argument("--build", help="for accept-retry-pass: the build `done` names")
    s.set_defaults(fn=cmd_owner_token)
