"""A crash recorded on the run's simulator, and whether it is the Incident's crash (`harness ios record`).

`start` and `stop` make the recording, so when it began and ended is the script's word and not the run's. `check` passes
only when the crash log's time is inside it and the top frames of the app's own code are those of the Incident's log.
The Verifier has no such crash to look at, so what rests on this is Run-attested.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path
from typing import NamedTuple

import core
import diagnosis

RECORD = "verify/recording.json"  # the last recording and what its check said
TOP = 3  # frames of the app's own code that have to match, or as many as the Incident's log has
FIRST_FRAME, FINALIZED = 20, 30  # seconds simctl may take to start, and to write the file

# `3   Demo   0x1022f4a10 Cart.total() + 96 (Cart.swift:14)`, as Apple's text report and Crashlytics write a frame.
FRAME = re.compile(r"^\s*#?\d+\s+(\S.*?)\s+0x[0-9a-fA-F]+\s+(\S.*?)\s*$")
CRASHED = (re.compile(r"(?i)^\s*(last exception backtrace|fatal exception)"), re.compile(r"(?i)\bcrashed\b"))
# What an optimised or an Objective-C copy of a function has in front of the function's own name.
COPY = re.compile(r"^(?:specialized|merged|@objc|@nonobjc) ")
# Frames the compiler made, and the start of the program, which every crash of the app has.
NOBODYS = re.compile(r"^(?:partial apply |.*\bthunk for |outlined |<deduplicated_symbol>|main$|static \S+\.\$main\(\)$)")


class Crash(NamedTuple):
    frames: list[tuple[str, str]]  # (image, symbol) of the thread that crashed, the innermost first
    own: set[str] = frozenset()    # the images the app brings along
    at: float = 0.0


# ---------------------------------------------------------------- reading a crash log

def image_name(name: str) -> str:
    """A debug build keeps the app's code in `<App>.debug.dylib`, a release build in `<App>`."""
    return name.removesuffix(".debug.dylib")


def read_ips(text: str) -> Crash | None:
    """Apple's JSON crash log: a line about the report, then the report. None when it is something else."""
    try:
        body = json.loads(text.partition("\n")[2])
        images, threads = body["usedImages"], body["threads"]
        names = [image_name(i.get("name") or Path(i.get("path") or "").name) for i in images]
        app, inside, _ = (body.get("procPath") or "").partition(".app/")
        own = {name for name, i in zip(names, images) if inside and (i.get("path") or "").startswith(app + inside)
               and ".xctest/" not in i["path"] and not name.startswith("libswift")}
        thrown = body.get("lastExceptionBacktrace") or threads[body["faultingThread"]]["frames"]
        return Crash([(names[f["imageIndex"]], f.get("symbol") or "") for f in thrown], own | {body["procName"]},
                     dt.datetime.strptime(body["captureTime"], "%Y-%m-%d %H:%M:%S.%f %z").timestamp())
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None


def read_text(text: str) -> Crash | None:
    """A crash as text. Only the thread that crashed counts: the one the line above it says so of, or the only one."""
    groups: list[tuple[str, list[tuple[str, str]]]] = []
    above, inside = "", False
    for line in text.splitlines():
        found = FRAME.match(line)
        if found:
            if not inside:
                groups.append((above, []))
            symbol = re.sub(r"\s\+\s\d+$", "", re.sub(r"\s\([^()]*:\d+\)$", "", found[2]))
            groups[-1][1].append((image_name(found[1]), symbol))
        elif line.strip():
            above = line
        inside = bool(found)
    for says in CRASHED:
        for title, frames in groups:
            if says.search(title):
                return Crash(frames)
    return Crash(groups[0][1]) if len(groups) == 1 else None


def own_code(crash: Crash, own: set[str]) -> list[str]:
    """The functions of the app that were running, the innermost first. '' for one the log gives no name of."""
    out: list[str] = []
    for image, symbol in crash.frames:
        if image not in own:
            continue
        while COPY.match(symbol):
            symbol = COPY.sub("", symbol)
        if symbol.startswith(("0x", "$s", "_$s")) or symbol == image:
            symbol = ""
        if not NOBODYS.match(symbol) and (not symbol or out[-1:] != [symbol]):
            out.append(symbol)
    return out


# ---------------------------------------------------------------- the check

def clock(at: float) -> str:
    return dt.datetime.fromtimestamp(at).astimezone().isoformat(timespec="milliseconds")


def compare(rec: dict, text: str, crash: Crash, incident: Crash | None) -> tuple[str, list[str]]:
    """(why this is not shown to be the Incident's crash, or ''; what was compared)."""
    lines = [f"recorded {clock(rec['started'])} to {clock(rec['ended'])} on simulator {rec['sim']}",
             f"crashed  {clock(crash.at)}"]
    why = []
    if rec["sim"].lower() not in text.lower():
        why.append(f"the crash log does not name the recorded simulator {rec['sim']}")
    if crash.at < rec["started"]:
        why.append(f"the crash is {rec['started'] - crash.at:.1f} s before the recording")
    elif crash.at > rec["ended"]:
        why.append(f"the crash is {crash.at - rec['ended']:.1f} s after the recording")
    if incident is None:
        return "; ".join([*why, "no crash can be read from the Incident's log"]), lines
    own = crash.own | incident.own
    theirs, ours = own_code(incident, own)[:TOP], own_code(crash, own)
    ours = ours[:len(theirs)]
    lines += ["", "top frames of the app's own code, the Incident's = the recording's"]
    lines += [f"{n}. {want or '(no symbol)'} {'=' if want and want == got else '≠'} {got or '(no symbol)'}"
              for n, (want, got) in enumerate(zip(theirs, ours + ["(none)"] * TOP), 1)]
    if not theirs:
        why.append("the Incident's log has no frame of the app's own code")
    elif "" in theirs or "" in ours:
        why.append("a top frame has no symbol, so the two logs cannot be compared")
    elif theirs != ours:
        why.append("a different Incident: the top frames of the app's own code are not the Incident's")
    return "; ".join(why), lines


def load(r) -> dict:
    path = r.dir / RECORD
    return json.loads(path.read_text()) if path.exists() else {}


def save(r, rec: dict) -> None:
    (r.dir / RECORD).parent.mkdir(exist_ok=True)
    (r.dir / RECORD).write_text(json.dumps(rec, indent=2) + "\n")


def recorded_crash(r) -> dict:
    """Adapter hook: what the last recording showed of the Incident on the deployed ref. {} when none was checked."""
    rec = load(r)
    if "why" not in rec:
        return {}
    why = rec["why"]
    if not why and rec["deployed"] != r.state().deployed_sha:
        why = "it was recorded for another deployed ref"
    return {"why": why, "said": rec["said"], "sha": rec["deployed"], "log": rec["output"], "recording": rec["video"]}


# ---------------------------------------------------------------- the recorder

def running(rec: dict) -> bool:
    """Whether the recorder is still there. Its command line is asked for, because a pid is used again."""
    if not rec.get("pid"):
        return False
    p = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(rec["pid"])], capture_output=True, text=True)
    return rec["video"] in p.stdout


def stop_recording(r) -> list[str]:
    """End the recording that runs, if one does. Its end is 0 when nobody knows when it stopped."""
    rec = load(r)
    if not rec.get("pid"):
        return []
    ended = 0.0
    if running(rec):
        ended = time.time()
        os.kill(rec["pid"], signal.SIGINT)
        until = ended + FINALIZED
        while running(rec) and time.time() < until:
            time.sleep(0.1)
        if running(rec):
            os.kill(rec["pid"], signal.SIGKILL)
            ended = 0.0
    save(r, {**rec, "pid": 0, "ended": ended})
    return [f"STOPPED recording {rec['video']}"]


def start(r, simctl: list[str], display: str = "") -> int:
    s, rec = r.state(), load(r)
    if not diagnosis.investigates(s) or not s.deployed_sha:
        raise core.Usage(f"{r.key} is no investigate run with a deployed ref: only an Incident's crash is recorded")
    if not s.sim_udid:
        raise core.Fail(f"no simulator claimed: `harness ios sim claim {r.key}` first")
    if running(rec):
        raise core.Fail(f"{rec['video']} is being recorded: `harness ios record stop {r.key}` first")
    n = rec.get("n", 0) + 1
    video, log = r.dir / "evidence" / f"recording-{n}.mov", r.dir / "logs" / f"recording-{n}.log"
    for path in (video, log):
        path.parent.mkdir(exist_ok=True)
    with log.open("w") as out:
        which = [f"--display={display}"] if display else []
        proc = subprocess.Popen([*simctl, "io", s.sim_udid, "recordVideo", "--codec=h264", *which, "--force", str(video)],
                                stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
    until = time.time() + FIRST_FRAME
    while "Recording started" not in log.read_text():
        if proc.poll() is not None or time.time() > until:
            proc.kill()
            raise core.Fail(f"the recording did not start: {log.read_text().strip()[-400:]} → {log}")
        time.sleep(0.05)
    save(r, {"n": n, "sim": s.sim_udid, "deployed": s.deployed_sha, "video": str(video), "pid": proc.pid,
             "started": time.time(), "ended": 0.0})
    print(f"RECORDING → {video}")
    return 0


def stop(r) -> int:
    stopped = stop_recording(r)
    if not stopped:
        raise core.Fail(f"nothing is being recorded: `harness ios record start {r.key}`")
    if not finished(load(r)):
        raise core.Fail("the recording ended by itself or wrote no file, so its end is not known: record again")
    print(stopped[0])
    return 0


def finished(rec: dict) -> bool:
    return bool(rec.get("ended")) and Path(rec["video"]).is_file() and Path(rec["video"]).stat().st_size > 0


def handed_over(r, given: str, crash: bytes) -> Path:
    """The Incident's crash log: a file of the evidence, and not the crash it is compared with."""
    path, folder = Path(given).resolve(), (r.dir / "evidence").resolve()
    if not path.is_file() or not path.is_relative_to(folder) or path.name.startswith("recording-"):
        raise core.Usage(f"--incident {given}: name the Incident's crash log under {folder}")
    if path.read_bytes() == crash:
        raise core.Usage(f"--incident {given} is the recorded crash itself")
    return path


def check(r, crash_file: str, incident_file: str) -> int:
    rec = load(r)
    if not rec:
        raise core.Fail(f"nothing was recorded: `harness ios record start {r.key}`")
    if rec.get("pid"):
        raise core.Fail(f"it is still being recorded: `harness ios record stop {r.key}` first")
    if not finished(rec):
        raise core.Fail("the end of the last recording is not known: record again")
    if not crash_file or not Path(crash_file).is_file():
        raise core.Usage(f"--crash {crash_file}: no such file")
    raw = Path(crash_file).read_bytes()
    text = raw.decode(errors="replace")
    crash = read_ips(text)
    if crash is None:
        raise core.Usage(f"--crash {crash_file} is no .ips crash log of the app")
    source = handed_over(r, incident_file, raw)
    told = source.read_text(errors="replace")
    why, lines = compare(rec, text, crash, read_ips(told) or read_text(told))
    said = f"RECORDING {'FAIL' if why else 'PASS'} {rec['n']} · " + (why or "the crash in the recording is the Incident's")
    video = Path(rec["video"])
    video.with_suffix(".ips").write_bytes(raw)
    output = video.with_suffix(".txt")
    names = [f"recording  evidence/{video.name}", f"crash log  evidence/{video.stem}.ips",
             f"Incident   {source.relative_to(r.dir.resolve())}"]
    output.write_text("\n".join([said, *names, *lines]) + "\n")
    save(r, {**rec, "why": why, "said": said, "output": str(output)})
    r.journal("found", said)
    print(output.read_text() + f"→ {output}")
    return 1 if why else 0
