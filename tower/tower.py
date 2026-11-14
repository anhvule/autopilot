#!/usr/bin/env python3
"""Tower: carries what needs the owner to their phone, and nothing else.

  tower.py run [--once] [--shadow] | check | rules [list | add <kind> <value> | remove <id>]

State lives in ~/.harness/tower/ ($HARNESS_HOME): config.toml · rules.toml (append-only) · seen.log ·
shadow.log. It reads the Autopilot's ledger and never writes it, sends nothing outward, and starts nothing.
Every event goes: Tower rules (script) → check against the real state → send or drop → remember in seen.log.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

RULE_KINDS = {"mute_repo", "mute_channel", "mute_keyword"}


def home() -> Path:
    return Path(os.environ.get("HARNESS_HOME") or Path.home() / ".harness")


def tower_dir() -> Path:
    return home() / "tower"


# ---------------------------------------------------------------- rules (append-only)

def read_rules(path: Path) -> list[dict]:
    """Active rules: every `add` line not cancelled by a later `cancel` line."""
    lines = tomllib.loads(path.read_text()).get("rule", []) if path.exists() else []
    cancelled = {l["cancels"] for l in lines if l.get("action") == "cancel"}
    return [l for l in lines if l.get("action") == "add" and l["id"] not in cancelled]


def append_rule(path: Path, action: str, kind: str = "", value: str = "", cancels: str = "") -> str:
    if action == "add" and kind not in RULE_KINDS:
        raise ValueError(f"rule kind must be one of {sorted(RULE_KINDS)}")
    rid = hashlib.sha1(f"{time.time()}{kind}{value}{cancels}".encode()).hexdigest()[:6]
    fields = [("id", rid), ("action", action)] + [(k, v) for k, v in
                                                  (("kind", kind), ("value", value), ("cancels", cancels)) if v]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:  # never rewritten: removal is a new line
        f.write("[[rule]]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in fields) + "\n")
    return rid


def muted(event: dict, rules: list[dict]) -> str | None:
    """The id of the first rule that mutes this event, or None."""
    for r in rules:
        v = r["value"].lower()
        if r["kind"] == "mute_repo" and event.get("repo", "").lower() == v:
            return r["id"]
        if r["kind"] == "mute_channel" and event.get("channel", "").lower() == v:
            return r["id"]
        if r["kind"] == "mute_keyword" and v in event.get("text", "").lower():
            return r["id"]
    return None


# ---------------------------------------------------------------- events from the ledger

NOTICE = {"blocked": "needs you", "delivered": "PR ready", "failed": "failed", "lost": "lost"}


def ledger_events(ledger_path: Path) -> list[dict]:
    if not ledger_path.exists():
        return []
    out = []
    for tid, rec in json.loads(ledger_path.read_text()).get("tickets", {}).items():
        if rec["status"] in NOTICE:
            detail = rec.get("detail", "")
            out.append({"key": f"ledger:{tid}:{rec['status']}:{hashlib.sha1(detail.encode()).hexdigest()[:8]}",
                        "source": "ledger", "ticket": tid, "status": rec["status"], "repo": rec.get("repo", ""),
                        "text": f"{NOTICE[rec['status']]} · {detail or tid}"})
    return out


def still_true(event: dict, ledger_path: Path) -> bool:
    """Check against the real state just before sending: a stale event is dropped."""
    if event["source"] != "ledger":
        return True
    rec = json.loads(ledger_path.read_text()).get("tickets", {}).get(event["ticket"], {})
    return rec.get("status") == event["status"]


# ---------------------------------------------------------------- the owner's chat only

def from_owner(update: dict, chat_id: int) -> bool:
    """Telegram updates from any other chat are dropped before anything reads them."""
    msg = update.get("message") or (update.get("callback_query") or {}).get("message") or {}
    return (msg.get("chat") or {}).get("id") == chat_id


class Telegram:
    def __init__(self, service: str = "harness-tower"):
        self.token = os.environ.get("TOWER_BOT_TOKEN") or subprocess.run(
            ["security", "find-generic-password", "-s", service, "-w"], capture_output=True, text=True).stdout.strip()

    def send(self, chat_id: int, text: str) -> None:
        data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
        urllib.request.urlopen(f"https://api.telegram.org/bot{self.token}/sendMessage", data, timeout=30).read()


# ---------------------------------------------------------------- the pass

class Seen:
    def __init__(self, path: Path):
        self.path = path
        self.keys = set(path.read_text().split()) if path.exists() else set()

    def add(self, key: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(key + "\n")
        self.keys.add(key)


def run_pass(cfg: dict, sender, shadow: bool = True) -> list[str]:
    """One check-once pass. Returns what was sent (or, in shadow mode, would have been)."""
    d, ledger = tower_dir(), home() / "autopilot" / "ledger.json"
    rules, seen, sent = read_rules(d / "rules.toml"), Seen(d / "seen.log"), []
    for ev in ledger_events(ledger):
        if ev["key"] in seen.keys or muted(ev, rules) or not still_true(ev, ledger):
            continue
        if shadow:
            d.mkdir(parents=True, exist_ok=True)
            with (d / "shadow.log").open("a") as f:
                f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} would send: {ev['text']}\n")
        else:
            sender.send(cfg["chat_id"], ev["text"])
        seen.add(ev["key"])
        sent.append(ev["text"])
    return sent


def load_config() -> dict:
    p = tower_dir() / "config.toml"
    cfg = {"chat_id": 0, "interval": 60, "shadow": True, **(tomllib.loads(p.read_text()) if p.exists() else {})}
    return cfg


def main(argv: list[str] | None = None, sender=None) -> int:
    p = argparse.ArgumentParser(prog="tower.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("run")
    s.add_argument("--once", action="store_true")
    s.add_argument("--shadow", action="store_true", help="log what would be sent; send nothing")
    sub.add_parser("check")
    s = sub.add_parser("rules")
    s.add_argument("action", nargs="?", default="list", choices=["list", "add", "remove"])
    s.add_argument("arg", nargs="*")
    a = p.parse_args(argv)
    cfg = load_config()

    if a.cmd == "check":
        problems = [] if cfg["chat_id"] else ["config: chat_id (the owner's Telegram chat) is empty"]
        problems += [] if os.environ.get("TOWER_BOT_TOKEN") or Telegram().token else ["no bot token in the Keychain"]
        print("\n".join(problems) or "OK")
        return 1 if problems else 0
    if a.cmd == "rules":
        path = tower_dir() / "rules.toml"
        if a.action == "add" and len(a.arg) == 2:
            print(f"added {append_rule(path, 'add', a.arg[0], a.arg[1])}")
        elif a.action == "remove" and len(a.arg) == 1:
            print(f"removed {append_rule(path, 'cancel', cancels=a.arg[0])}")
        elif a.action == "list":
            for r in read_rules(path):
                print(f"{r['id']}  {r['kind']}  {r['value']}")
        else:
            p.error("rules add <kind> <value> | rules remove <id> | rules list")
        return 0

    shadow = a.shadow or cfg["shadow"]
    sender = sender or (None if shadow else Telegram())
    while True:
        for line in run_pass(cfg, sender, shadow):
            print(("[shadow] " if shadow else "") + line)
        if a.once:
            return 0
        time.sleep(cfg["interval"])


if __name__ == "__main__":
    sys.exit(main())
