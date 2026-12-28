"""The iOS adapter's guard rules: the Tap guard, taps from the shell, and the one command that may name a secret file.

It also keeps what those rules read: the last UI snapshot, the labels a screenshot was taken with, and the tx arming.
Each rule returns the refusal, or ''.
"""
from __future__ import annotations

import fcntl
import json
import re
import time
from pathlib import Path

import core
from adapters.protocol import Call, GuardRules
from shell_words import (basename, env_split_scripts, is_python, peel_wrappers, shell_is_indirect, split_commands,
                         tokenize)

TX_ARM_MINUTES = 15
DEFAULT_VALUE_WORDS = ["buy", "sell", "send", "pay", "confirm", "sign", "withdraw", "transfer", "deposit",
                       "swap", "approve", "purchase", "checkout", "subscribe", "place order", "submit order"]

TAP_TOOLS = re.compile(r"^mcp__.+__(tap|long_press|touch|batch)$")
UI_TOOLS = re.compile(r"^mcp__.+__\w+$")
SHELL_TAP_MSG = ("shell taps are refused during an iOS run. Use the UI driver, "
                 "not axe, idb ui, cliclick, or osascript clicks.")
INDIRECT_SHELL_MSG = ("indirect shell commands are refused during an iOS run. "
                      "eval, a variable as the command word, and bash -c or sh -c can hide a tap.")
TYPE_LITERAL_MSG = ("`harness ios type` must be the whole command: `--text-env VAR --env-file PATH` "
                    "with a literal path, or `--otp` alone. A substitution, another flag, "
                    "or a second command can read the secret.")
VALUE_TAP_MSG = ("'{label}' looks value-moving. Only a [tx] proof may tap it: "
                 "`harness.py ios tx arm <T> A<n> --account <test account>`, on a test account only.")
SNAPSHOT_MAX_AGE = 60
STALE_SNAPSHOT_MSG = ("the UI snapshot is older than 60 seconds. "
                      "Take snapshot_ui again before tapping.")
NO_FRAME_MSG = ("the UI snapshot has no frames, so the guard cannot see what the tap would hit. "
                "Take snapshot_ui again.")
VISIBLE_VALUE_MSG = ("'{name}' is value-moving and this snapshot has no frames, "
                     "so the guard cannot tell what a tap would hit. The tap is refused.")
INCOMPLETE_MSG = ("the UI snapshot does not list every element, so a value control may be hidden. "
                  "The tap is refused.")
COVERED_TAP_MSG = ("'{label}' is covered by '{cover}', which looks value-moving. "
                   "The tap would hit that control, so it is refused.")
CACHE = "ui-refs.json"
CACHE_MSG = f"{CACHE} is the guard's snapshot cache. Leave it alone."


def tx_armed(state: core.State) -> bool:
    at = state.tx_armed_at
    try:
        return bool(state.tx_armed) and time.time() - float(at) < TX_ARM_MINUTES * 60
    except ValueError:
        return False


def word_list(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    return [str(word).strip() for word in raw if str(word).strip()]


def approval_words(cfg: dict) -> list[str]:
    """Confirm, Approve, and `[ios] approve_words`. A tap on these needs a tx arming."""
    words, seen = [], set()
    for word in ["confirm", "approve", *word_list((cfg.get("ios") or {}).get("approve_words"))]:
        key = word.casefold()
        if key not in seen:
            seen.add(key)
            words.append(word)
    return words


def _labels_path(main: Path, ticket: str) -> Path:
    return main / "task" / ticket / "verify" / "ui-labels.json"


def _captures_path(main: Path, ticket: str) -> Path:
    return main / "task" / ticket / "verify" / "captures.json"


def write_snapshot_labels(main: Path, ticket: str, labels: list[str]) -> None:
    path = _labels_path(main, ticket)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(list(labels)))


def read_snapshot_labels(main: Path, ticket: str) -> list[str] | None:
    """Labels from the latest UI snapshot, or None when this run has not snapshotted yet."""
    path = _labels_path(main, ticket)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    if not isinstance(data, list):
        return None
    return [str(label) for label in data]


def record_capture(main: Path, ticket: str, image: Path, labels: list[str]) -> None:
    """Remember one simulator screenshot and the labels of the snapshot it was taken with."""
    path = _captures_path(main, ticket)
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    if path.is_file():
        try:
            loaded = json.loads(path.read_text())
        except json.JSONDecodeError:
            loaded = []
        if isinstance(loaded, list):
            entries = [entry for entry in loaded if isinstance(entry, dict)]
    key = str(image.resolve())
    entries = [entry for entry in entries if entry.get("path") != key]
    entries.append({"path": key, "labels": list(labels)})
    path.write_text(json.dumps(entries))


def capture_for(main: Path, ticket: str, image: Path) -> dict | None:
    path = _captures_path(main, ticket)
    if not path.is_file():
        return None
    try:
        entries = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    if not isinstance(entries, list):
        return None
    key = str(image.resolve())
    for entry in reversed(entries):
        if isinstance(entry, dict) and entry.get("path") == key and isinstance(entry.get("labels"), list):
            return entry
    return None


def _frame(x, y, w, h) -> dict | None:
    try:
        x, y, w, h = float(x), float(y), float(w), float(h)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0 or x != x or y != y or w != w or h != h:
        return None
    return {"x": x, "y": y, "width": w, "height": h}


def _frame_of(node: dict) -> dict | None:
    raw = node.get("frame")
    if isinstance(raw, dict):
        return _frame(raw.get("x"), raw.get("y"), raw.get("width", raw.get("w")), raw.get("height", raw.get("h")))
    return None


def _element(ref: str, label: str, identifier: str, value: str, frame) -> dict:
    return {"ref": ref, "label": label or "", "identifier": identifier or "",
            "value": value or "", "frame": frame}


def _ref_of(node: dict) -> str | None:
    # Action hints carry elementRef and no frame. They are not elements.
    if "action" in node and "frame" not in node and "role" not in node and "ref" not in node:
        return None
    ref = node.get("ref") if isinstance(node.get("ref"), str) else None
    if ref is None and isinstance(node.get("elementRef"), str):
        ref = node["elementRef"]
    if isinstance(ref, str) and re.fullmatch(r"e\d+", ref):
        return ref
    return None


def snapshot_record(response) -> dict | None:
    """Elements from a UI snapshot, or None when the response names none.

    mobilebuildmcp 2.7.1's MCP capture is compact: `targets`, `scroll` and `text`
    are `ref|action|role|label|value|id` rows, and `count` is how many elements the
    screen really has. That capture has no frames. An `elements` array with a frame
    on every element is draw order (later drawn on top) and is hit-tested. Compact
    row order is not draw order, so it never supplies the hit-test.
    """
    arrays: list[list[dict]] = []
    compact: list[dict] = []
    compact_at: dict[str, int] = {}
    counts: list[int] = []
    pipe_row = re.compile(r"^(e\d+)\|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|(.*)$")

    def add_compact(ref: str, label: str, identifier: str, value: str, frame) -> None:
        if ref in compact_at:
            el = compact[compact_at[ref]]
            if el["frame"] is None and frame is not None:
                el["frame"] = frame
            if not el["label"] and label:
                el["label"] = label
            if not el["identifier"] and identifier:
                el["identifier"] = identifier
            if not el["value"] and value:
                el["value"] = value
            return
        compact_at[ref] = len(compact)
        compact.append(_element(ref, label, identifier, value, frame))

    def take_array(items: list) -> None:
        parsed = []
        for node in items:
            if not isinstance(node, dict):
                return
            ref = _ref_of(node)
            if ref is None:
                return
            label = node.get("label") if isinstance(node.get("label"), str) else ""
            ident = node.get("identifier") if isinstance(node.get("identifier"), str) else ""
            value = node.get("value") if isinstance(node.get("value"), str) else ""
            parsed.append(_element(ref, label, ident, value, _frame_of(node)))
        if parsed:
            arrays.append(parsed)

    def from_line(line: str) -> bool:
        pipe = pipe_row.match(line.strip())
        if pipe:
            add_compact(pipe.group(1), pipe.group(4), pipe.group(6).strip(), pipe.group(5).strip(), None)
            return True
        m = re.match(r"^\W*(e\d+)\b(.*)$", line.strip())
        if not m:
            return False
        rest = m.group(2)
        quoted = re.findall(r'"([^"]*)"', rest)
        ident = re.search(r"\bid(?:entifier)?[=:]\s*(\S+)", rest)
        bracket = re.search(
            r"\[(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)\]",
            rest)
        frame = _frame(*bracket.groups()) if bracket else None
        add_compact(m.group(1), " ".join(quoted), ident.group(1) if ident else "", "", frame)
        return True

    def from_text(text: str) -> None:
        stripped = text.strip()
        if stripped[:1] in "[{":
            try:
                walk(json.loads(stripped))
                return
            except json.JSONDecodeError:
                pass
        for line in text.splitlines():
            from_line(line)

    def walk(node) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("count"), int):
                counts.append(node["count"])
            elems = node.get("elements")
            if isinstance(elems, list) and elems:
                take_array(elems)
            for key in ("targets", "scroll", "text"):
                rows = node.get(key)
                if isinstance(rows, list):
                    for row in rows:
                        if isinstance(row, str):
                            from_line(row)
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, str):
            from_text(node.replace('\\"', '"'))

    walk(response)
    if arrays:
        framed_arrays = [items for items in arrays if all(item["frame"] for item in items)]
        elements = max(framed_arrays or arrays, key=len)
    elif compact:
        elements = compact
    else:
        return None
    framed = all(item["frame"] for item in elements)
    complete = not counts or max(counts) <= len(elements)
    return {"elements": elements, "framed": framed, "complete": complete}


def read_snapshot(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
        return None
    elements = [el for el in data["elements"] if isinstance(el, dict) and isinstance(el.get("ref"), str)]
    if not elements:
        return None
    if isinstance(data.get("framed"), bool):
        framed = data["framed"]
    else:
        framed = all(_frame_of(el) for el in elements)
    complete = data["complete"] if isinstance(data.get("complete"), bool) else True
    return {"at": data.get("at"), "elements": elements, "framed": framed, "complete": complete}


def centre(frame: dict) -> tuple[float, float]:
    return frame["x"] + frame["width"] / 2, frame["y"] + frame["height"] / 2


def contains(frame: dict, x: float, y: float) -> bool:
    return frame["x"] <= x <= frame["x"] + frame["width"] and frame["y"] <= y <= frame["y"] + frame["height"]


def el_name(el: dict) -> str:
    return el.get("label") or el.get("value") or el.get("identifier") or "control"


def snapshot_labels(response) -> list[str] | None:
    """Labels of elements in a UI snapshot, or None when this response has none.

    None leaves the previous snapshot in place. An element with a nested frame
    still counts: a flat `{...}` scan drops it.
    """
    found: list[str] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            ref = node.get("ref") if isinstance(node.get("ref"), str) else node.get("elementRef")
            if isinstance(ref, str) and re.fullmatch(r"e\d+", ref):
                found.append(str(node.get("label") or ""))
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, str):
            text = node.strip()
            if text[:1] in "[{":
                try:
                    walk(json.loads(text))
                except json.JSONDecodeError:
                    return

    walk(response)
    if found:
        return found
    record = snapshot_record(response)
    if not record:
        return None
    return [el.get("label", "") for el in record["elements"]]


def value_runs(call: Call) -> list[core.State]:
    if not call.main or not call.config.get("app", {}).get("moves_value"):
        return []
    return core.active_runs(call.main)


def active_ios_runs(call: Call) -> list[core.State]:
    if not call.main or core.adapter_name(call.config) != "ios":
        return []
    return core.active_runs(call.main)


def in_ios_run(call: Call) -> bool:
    """True when the call is made inside a checkout that has an active iOS run."""
    if not active_ios_runs(call):
        return False
    here, main = Path(call.cwd).resolve(), call.main.resolve()
    return here == main or here.is_relative_to(main)


def ref_cache(main_dir: Path, run: dict) -> Path:
    return main_dir / "task" / run.must(core.State.ticket) / "verify" / CACHE


def is_value(el: dict, words: list[str]) -> bool:
    label = el.get("label", "").lower()
    value = el.get("value", "").lower() if isinstance(el.get("value"), str) else ""
    ident = re.sub(r"[\s_-]", "", (el.get("identifier") or "").lower())

    def word_in(text: str) -> bool:
        return any(re.search(rf"\b{re.escape(w.lower())}\b", text) for w in words)

    return word_in(label) or word_in(value) or any(w.lower().replace(" ", "") in ident for w in words if w)


_IMAGE_PATH = re.compile(
    r"(?<![\w./])((?:/|\.{1,2}/)[^\s'\"`<>]+?\.(?:png|jpe?g|gif|mp4|mov))", re.I)


def image_paths(response) -> list[str]:
    """Screenshot files named by a UI-driver response: a screenshotPath field, or a path in its text."""
    found = []

    def add(raw) -> None:
        if isinstance(raw, str) and raw and raw not in found:
            found.append(raw)

    def walk(node, key=None) -> None:
        if isinstance(node, str):
            if key == "screenshotPath":
                add(node)
            for match in _IMAGE_PATH.finditer(node):
                add(match.group(1))
        elif isinstance(node, dict):
            for child_key, child in node.items():
                walk(child, child_key)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(response)
    return found


def after(call: Call) -> None:
    """Keep what a UI tool showed: the screen a later tap is judged by, and the labels a screenshot was taken with."""
    event, main_dir, tool = call.event, call.main, call.tool
    if not UI_TOOLS.match(tool):
        return
    response = event.get("tool_response")
    runs = value_runs(call)
    ios_runs = active_ios_runs(call)
    leaf = tool.rsplit("__", 1)[-1]
    # A snapshot replaces the cached screen. A tap ack that merely names one ref does not,
    # or a later tap would be judged against a screen that no longer shows the covers.
    # Only a snapshot replaces the cached screen. A tap result must not, or the next
    # tap is judged against a screen that no longer shows the covers.
    if runs and leaf in ("snapshot_ui", "wait_for_ui"):
        record = snapshot_record(response)
        if record:
            payload = json.dumps({"at": time.time(), **record})
            for run in runs:
                path = ref_cache(main_dir, run)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(payload)
    # Only a snapshot_ui that actually names elements replaces the stored labels.
    # An empty or unrelated tool response must not wipe a secret screen.
    if ios_runs and leaf == "snapshot_ui":
        labels = snapshot_labels(response)
        if labels is not None:
            for run in ios_runs:
                write_snapshot_labels(main_dir, run.must(core.State.ticket), labels)
    if not ios_runs or leaf != "screenshot":
        return
    cwd = Path(event.get("cwd") or ".")
    fresh = snapshot_labels(response)
    for run in ios_runs:
        labels = fresh if fresh is not None else read_snapshot_labels(main_dir, run.must(core.State.ticket))
        if labels is None:
            continue
        for raw in image_paths(response):
            image = Path(raw)
            if not image.is_absolute():
                image = cwd / image
            record_capture(main_dir, run.must(core.State.ticket), image, labels)


def _osascript_taps(tokens: list[str], depth: int) -> bool:
    source, i = [], 1
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("-e", "-l", "--language") and i + 1 < len(tokens):
            if tok == "-e":
                source.append(tokens[i + 1])
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        source.append(tok)
        i += 1
    text = "\n".join(source)
    for inner in re.findall(r"""do shell script\s+(?:"([^"]*)"|'([^']*)')""", text, re.I):
        script = inner[0] or inner[1]
        if command_invokes_tap(script, depth + 1):
            return True
    if re.search(r"\bAXPress\b", text):
        return True
    stripped = re.sub(r'"[^"]*"|\'[^\']*\'', '""', text)
    return bool(re.search(r"\bclick\b", stripped, re.I))


def command_invokes_tap(segment: str, depth: int = 0) -> bool:
    """True when this simple command invokes axe, idb ui, cliclick, or an osascript click."""
    if depth > 3:
        return False
    tokens = peel_wrappers(tokenize(segment))
    if not tokens:
        return False
    name = basename(tokens[0])
    if name in ("axe", "cliclick"):
        return True
    if name == "idb" and any(t.lower() == "ui" for t in tokens[1:]):
        return True
    if name == "osascript" and _osascript_taps(tokens, depth):
        return True
    return False


def shell_invokes_tap(cmd: str) -> bool:
    return any(command_invokes_tap(part) for part in split_commands(cmd))


def is_ios_type_command(cmd: str) -> bool:
    """Exactly one `harness ios type` shape, and nothing else.

    The seed shape is `--text-env VAR --env-file PATH`. The OTP shape is `--otp`
    alone. A leading `python` / `python3` is the way the harness is launched.
    A second command, a reader, or any other flag is not this carve-out.
    """
    # A `$`, backtick, or process substitution is not a literal path. The shell would
    # expand it before the script reads the file, and the value can land in an error.
    # `env -S` hides a second command, and assigning HARNESS_AXE swaps the program
    # that receives the secret on stdin.
    if any(mark in cmd for mark in ("$", "`", "<(", ">(")):
        return False
    if re.search(r"(?:^|[\s;|&])HARNESS_AXE=", cmd):
        return False
    if env_split_scripts(cmd):
        return False
    parts = [part for part in split_commands(cmd) if part.strip()]
    if len(parts) != 1:
        return False
    tokens = peel_wrappers(tokenize(parts[0]))
    if not tokens:
        return False
    if is_python(tokens[0]):
        tokens = tokens[1:]
    if not tokens or basename(tokens[0]) not in ("harness", "harness.py"):
        return False
    rest = tokens[1:]
    if len(rest) < 2 or rest[0] != "ios" or rest[1] != "type":
        return False
    env_var = env_file = None
    saw_otp = False
    positionals = []
    i = 2
    while i < len(rest):
        tok = rest[i]
        if tok == "--otp":
            saw_otp = True
            i += 1
            continue
        if tok in ("--text-env", "--env-file"):
            if i + 1 >= len(rest) or rest[i + 1].startswith("-"):
                return False
            if tok == "--text-env":
                env_var = rest[i + 1]
            else:
                env_file = rest[i + 1]
            i += 2
            continue
        if tok.startswith("-"):
            return False
        positionals.append(tok)
        i += 1
    if len(positionals) > 1:
        return False
    if saw_otp:
        return not env_var and not env_file
    return bool(env_var) and bool(env_file)


def choose_armed(runs: list[core.State], cwd: str):
    """The one armed run this tap belongs to, or 'many' when that is ambiguous."""
    armed = [run for run in runs if tx_armed(run)]
    if not armed:
        return None
    here = Path(cwd).resolve()
    matched = []
    for run in armed:
        wt = run.worktree
        if not wt:
            continue
        root = Path(wt).resolve()
        if here == root or here.is_relative_to(root):
            matched.append(run)
    if len(matched) == 1:
        return matched[0]
    if len(matched) > 1 or len(armed) > 1:
        return "many"
    return armed[0]


def consume_tx(main_dir: Path, run: core.State, label: str) -> bool:
    """Clear the arming under a lock. False when it was already gone."""
    ticket = run.ticket
    path = main_dir / "task" / ticket / "state.yaml"
    lock_path = path.with_name(".tx.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = core.read_state(path) if path.exists() else core.State()
        if not tx_armed(state):
            return False
        item = state.tx_armed
        r = core.Run(ticket, main_dir)
        r.set(tx_armed="", tx_armed_at="", tx_account="")
        r.journal("decided", f"tx tap consumed for {item}: {label}")
        return True


def tap_problem(call: Call) -> str:
    """Why this tap is refused, or ''. It holds in every repo that moves value, whichever adapter it uses."""
    tool, inp, main_dir = call.tool, call.inp, call.main
    runs = value_runs(call)
    if not runs or not TAP_TOOLS.match(tool):
        return ""
    kind = tool.rsplit("__", 1)[-1]
    refs = [st.get("elementRef") for st in inp.get("steps", [])] if kind == "batch" else [inp.get("elementRef")]
    if kind == "touch" or not all(refs):
        return ("this app moves value: raw coordinate touches are refused. Tap by elementRef from snapshot_ui, "
                "so the guard can read the control's label.")
    snaps = []
    for run in runs:
        snap = read_snapshot(ref_cache(main_dir, run))
        if snap:
            snaps.append(snap)
    words = list(call.config.get("ios", {}).get("value_words", DEFAULT_VALUE_WORDS)) + approval_words(call.config)
    value_hits = []
    for ref in refs:
        snap = None
        snap_at = None
        for candidate in snaps:
            if not any(el.get("ref") == ref for el in candidate["elements"]):
                continue
            try:
                at = float(candidate.get("at"))
            except (TypeError, ValueError):
                at = float("-inf")
            if snap is None or at >= snap_at:
                snap, snap_at = candidate, at
        if snap is None:
            return f"unknown elementRef {ref}: take snapshot_ui first so the guard can read what it is."
        try:
            age = time.time() - float(snap.get("at"))
        except (TypeError, ValueError):
            age = SNAPSHOT_MAX_AGE + 1
        if age > SNAPSHOT_MAX_AGE:
            return STALE_SNAPSHOT_MSG
        if not snap.get("complete", True):
            return INCOMPLETE_MSG
        elements = snap["elements"]
        idx, el = next((pair for pair in enumerate(elements) if pair[1].get("ref") == ref), (None, None))
        if idx is None or not isinstance(el, dict):
            return f"unknown elementRef {ref}: take snapshot_ui first so the guard can read what it is."
        if not snap.get("framed"):
            # Compact capture: no frames, so no hit-test. A listed value control
            # refuses every tap. A screen that lists none is safe.
            shown = next((item for item in elements if is_value(item, words)), None)
            if shown is not None:
                return VISIBLE_VALUE_MSG.format(name=el_name(shown))
            continue
        frame = _frame_of(el)
        later = elements[idx + 1:]
        if frame is None or any(_frame_of(other) is None for other in later):
            return NO_FRAME_MSG
        x, y = centre(frame)
        # The last element drawn whose frame contains the point is the one the tap hits.
        cover = None
        for other in reversed(later):
            box = _frame_of(other)
            if box and contains(box, x, y):
                cover = other
                break
        if cover is not None and is_value(cover, words):
            return COVERED_TAP_MSG.format(label=el_name(el), cover=el_name(cover))
        if is_value(el, words):
            value_hits.append(el)
    if not value_hits:
        return ""
    armed = choose_armed(runs, call.cwd)
    if not armed:
        return VALUE_TAP_MSG.format(label=value_hits[0].get("label") or value_hits[0].get("identifier"))
    if armed == "many":
        return "more than one tx arming is active. Disarm the run you are not proving, then arm again."
    if len(value_hits) > 1:
        return "one arming allows one value-moving tap. Split the batch and arm again for the next one."
    el = value_hits[0]
    if not consume_tx(main_dir, armed, el.get("label") or el.get("identifier") or "value-moving control"):
        return VALUE_TAP_MSG.format(label=el.get("label") or el.get("identifier"))
    return ""


def shell_problem(call: Call) -> str:
    cmd = call.inp.get("command", "")
    if CACHE in cmd:
        return CACHE_MSG
    if in_ios_run(call):
        if (re.search(r"\bios\s+type\b", cmd) and ("--env-file" in cmd or "--otp" in cmd)
                and not is_ios_type_command(cmd)):
            return TYPE_LITERAL_MSG
        if shell_is_indirect(cmd):
            return INDIRECT_SHELL_MSG
        if shell_invokes_tap(cmd) or any(shell_invokes_tap(script) for script in env_split_scripts(cmd)):
            return SHELL_TAP_MSG
    return ""


def types_a_secret(call: Call) -> bool:
    """The type command names the env file on purpose. It reads the file itself and prints only the length.

    A compound command is not this carve-out, so `&& cat` still fails.
    """
    return in_ios_run(call) and is_ios_type_command(call.inp.get("command", ""))


def edit_problem(call: Call, path: str) -> str:
    return CACHE_MSG if Path(path).name == CACHE else ""


RULES = GuardRules(tool=tap_problem, shell=shell_problem, edit=edit_problem, reads_secret_itself=types_a_secret, after=after)
