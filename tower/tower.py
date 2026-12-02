#!/usr/bin/env python3
"""Tower: carries what needs the owner to their phone, and nothing else.

  tower.py run [--once] [--shadow] | check | rules [list | add <kind> <value> | remove <id>]

State lives in ~/.harness/tower/ ($HARNESS_HOME): config.toml · rules.toml (append-only) · seen.log ·
shadow.log · slack_pulled_at. It reads the Autopilot's ledger and never writes it, sends nothing outward,
and starts nothing. Mentions of `slack_mention` plus configured channels are pulled on a 15-minute cadence, sorted by
Haiku into my_work or silent, checked once and kept nowhere (no inbox). Every survivor goes: Tower rules
(script) → check against the real state → send or drop → remember in seen.log.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "build" / "scripts"))
import harness  # noqa: E402  (parse_clarify only: Tower never writes a run folder)

HUB = PLUGIN / "skills" / "hub" / "scripts" / "hub.py"
RULE_KINDS = {"mute_repo", "mute_channel", "mute_keyword"}
SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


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
    """The id of the first rule that mutes this event, or None. Needs-you events are never muted."""
    if event.get("urgent"):
        return None
    for r in rules:
        v = r["value"].lower()
        if r["kind"] == "mute_repo" and event.get("repo", "").lower() == v:
            return r["id"]
        if r["kind"] == "mute_channel" and v and v in {
                str(event.get("channel") or "").lower(), str(event.get("channel_id") or "").lower()}:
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
                        "source": "ledger", "urgent": rec["status"] == "blocked", "ticket": tid, "status": rec["status"], "repo": rec.get("repo", ""),
                        "text": f"{NOTICE[rec['status']]} · {detail or tid}",
                        # a needs-you notice never carries a mute button; the quieter kinds propose one
                        "buttons": [] if rec["status"] == "blocked" or not rec.get("repo") else
                                   [(f"Mute {rec['repo']}", f"rule|add|mute_repo|{rec['repo']}")]})
    return out


def split_options(options: str) -> list[str]:
    return [o.strip() for o in re.split(r"\s*\|\s*|;\s*", options) if o.strip()]


def clarify_events(patterns: list[str]) -> list[dict]:
    """Questions the hub marked NEEDS-OWNER, as events with one button per option."""
    out = []
    for pattern in patterns:
        for f in sorted(glob.glob(pattern)):
            path, slug = Path(f), Path(f).parent.parent.name
            for q in harness.parse_clarify(path):
                if q.get("status") != "NEEDS-OWNER":
                    continue
                opts = split_options(q.get("options", ""))
                out.append({"key": f"clarify:{slug}:{path.stem}:{q['id']}", "source": "clarify", "urgent": True, "path": f,
                            "ticket": path.stem, "qid": q["id"], "repo": "", "slug": slug,
                            "text": f"question · {path.stem} {q['id']}: {q.get('context', '')}",
                            "buttons": [(o, f"ans|{slug}|{path.stem}|{q['id']}|{i}") for i, o in enumerate(opts)]})
    return out


def still_true(event: dict, ledger_path: Path) -> bool:
    """Check against the real state just before sending: a stale event is dropped."""
    if event["source"] == "clarify":
        return any(q["id"] == event["qid"] and q.get("status") == "NEEDS-OWNER"
                   for q in harness.parse_clarify(Path(event["path"])))
    if event["source"] != "ledger":
        return True
    rec = json.loads(ledger_path.read_text()).get("tickets", {}).get(event["ticket"], {})
    return rec.get("status") == event["status"]


# ---------------------------------------------------------------- Slack check-once ingest

def sort_slack(msg: dict, sorter) -> str:
    """Haiku sorts each Slack message into 'my_work' or 'silent' before any send path."""
    label = sorter(msg)
    if label not in ("my_work", "silent"):
        raise ValueError(f"slack sort must be my_work or silent, got {label!r}")
    return label


def make_haiku_sorter(cfg: dict, run=subprocess.run):
    """Shell out to the configured Haiku CLI; reply must be my_work or silent."""
    ai = ((cfg.get("ai") or {}).get("haiku") or {})
    cmd, model = ai.get("cmd", "claude"), ai.get("model", "haiku")

    def sorter(msg: dict) -> str:
        prompt = ("Classify this Slack message for the owner. "
                  "Reply with exactly one token: my_work or silent.\n"
                  "my_work = needs the owner's attention or action. silent = noise.\n\n"
                  f"Message:\n{msg.get('text', '')}")
        p = run([cmd, "--model", model, "-p", prompt], capture_output=True, text=True, timeout=60)
        raw = (p.stdout or "").strip().lower() if p.returncode == 0 and (p.stdout or "").strip() else ""
        line = raw.splitlines()[0].strip() if raw else ""
        parts = [w.strip(".,!:;") for w in line.replace("-", " ").replace("_", " ").split()]
        return "my_work" if parts[:2] == ["my", "work"] or parts[:1] == ["mywork"] else "silent"

    return sorter


_CHANNEL_ID = re.compile(r"^[CGD][A-Z0-9]{8,}$")
_CHANNEL_MISS = ("channel_not_found", "not_in_channel", "is_archived")
_USER_ID = re.compile(r"[UW][A-Z0-9]+")


def keychain_slack_token(service: str = "harness-tower-slack") -> str:
    return subprocess.run(
        ["security", "find-generic-password", "-s", service, "-w"],
        capture_output=True, text=True).stdout.strip()


def mention_query(target: str, oldest: str | None = None) -> str:
    """Slack search query for messages that mention the configured user or bot."""
    target = (target or "").strip()
    if not target:
        return ""
    if re.fullmatch(r"<@" + _USER_ID.pattern + r">", target):
        q = target
    elif _USER_ID.fullmatch(target):
        q = f"<@{target}>"
    elif target.startswith("@"):
        q = target
    else:
        q = "@" + target
    if oldest:
        try:
            # Slack after:YYYY-MM-DD excludes that date, and search uses the
            # token user's timezone. Two UTC days before the cursor keeps the
            # cursor day inside the window.
            day = time.strftime("%Y-%m-%d", time.gmtime(float(oldest) - 2 * 86400))
        except (TypeError, ValueError, OSError, OverflowError):
            day = ""
        if day:
            q = f"{q} after:{day}"
    return q


class Slack:
    """Pull-only client: mentions of one user, plus channel history keyed by channel id."""

    def __init__(self, token: str | None = None, service: str = "harness-tower-slack"):
        self.token = token or os.environ.get("TOWER_SLACK_TOKEN") or keychain_slack_token(service)
        self._names: dict[str, str] | None = None

    def call(self, method: str, **fields) -> dict:
        data = urllib.parse.urlencode({k: v for k, v in fields.items() if v is not None}).encode()
        req = urllib.request.Request(
            f"https://slack.com/api/{method}", data=data,
            headers={"Authorization": f"Bearer {self.token}",
                     "Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=40) as r:
            body = json.load(r)
        if not body.get("ok"):
            raise RuntimeError(f"slack {method}: {body.get('error', 'unknown')}")
        return body

    def pull(self, channels: list[str], oldest: str | None = None, mention: str | None = None) -> list[dict]:
        """Mentions first, then each channel. A failed channel does not drop the rest."""
        out, seen_keys = [], set()

        def add(msg: dict) -> None:
            cid, ts = msg.get("channel_id") or msg.get("channel"), msg.get("ts")
            if not cid or not ts or (cid, ts) in seen_keys:
                return
            seen_keys.add((cid, ts))
            out.append(msg)

        if str(mention or "").strip():
            for msg in self._mentions(str(mention), oldest):
                add(msg)
        for ch in channels:
            try:
                rows = self._history(ch, oldest)
            except RuntimeError as err:
                # a missing or closed channel must not drop mentions; other errors retry next tick
                if not any(code in str(err) for code in _CHANNEL_MISS):
                    raise
                continue
            for msg in rows:
                add(msg)
        return out

    def _mentions(self, target: str, oldest: str | None = None) -> list[dict]:
        query = mention_query(target, oldest)
        if not query:
            return []
        body = self.call("search.messages", query=query, sort="timestamp", sort_dir="desc", count="20")
        matches = (body.get("messages") or {}).get("matches") or []
        out = []
        for m in matches:
            if not m.get("ts"):
                continue
            ch = m.get("channel") or {}
            cid, name = ch.get("id") or "", ch.get("name") or ""
            if not cid:  # no stable id: skip rather than key the same message two ways
                continue
            out.append({"channel": cid, "channel_id": cid, "name": name or cid,
                        "ts": m["ts"], "text": m.get("text", ""), "mention": True})
        return out

    def resolve_channel(self, spec: str) -> tuple[str | None, str]:
        """Configured id or name → (channel id, display name). Unknown names resolve to no id."""
        bare = (spec or "").strip().lstrip("#")
        if not bare:
            return None, ""
        if _CHANNEL_ID.match(bare):
            return bare, self._name_for_id(bare) or bare
        cid = self._id_for_name(bare)
        return (cid, bare) if cid else (None, bare)

    def _ensure_directory(self) -> None:
        """Load channel names once. A failed list leaves the cache unset and raises."""
        if getattr(self, "_names", None) is not None:
            return
        names: dict[str, str] = {}
        ids: dict[str, str] = {}
        cursor, seen_cursors = "", set()
        while True:
            body = self.call("conversations.list", limit="200",
                             types="public_channel,private_channel",
                             exclude_archived="true", cursor=cursor or None)
            for ch in body.get("channels") or []:
                if ch.get("name") and ch.get("id"):
                    names[ch["name"].lower()] = ch["id"]
                    ids[ch["id"]] = ch["name"]
            cursor = ((body.get("response_metadata") or {}).get("next_cursor") or "").strip()
            if not cursor or cursor in seen_cursors:
                break
            seen_cursors.add(cursor)
        self._names = names
        self._ids = ids

    def _id_for_name(self, name: str) -> str | None:
        self._ensure_directory()
        return self._names.get(name.lower())

    def _name_for_id(self, cid: str) -> str:
        """Display name for an id. A failed list does not block history for that id."""
        try:
            self._ensure_directory()
        except RuntimeError:
            return ""
        return (getattr(self, "_ids", None) or {}).get(cid, "")

    def _history(self, channel: str, oldest: str | None = None) -> list[dict]:
        cid, name = self.resolve_channel(channel)
        if not cid:
            return []
        fields: dict = {"channel": cid, "limit": "20"}
        if oldest and str(oldest).strip():
            fields["oldest"] = str(oldest).strip()
        body = self.call("conversations.history", **fields)
        return [{"channel": cid, "channel_id": cid, "name": name or cid,
                 "ts": m["ts"], "text": m.get("text", ""), "mention": False}
                for m in body.get("messages") or [] if m.get("ts") and not m.get("subtype")]


def slack_key(msg: dict) -> str:
    ident = msg.get("channel_id") or msg["channel"]
    return f"slack:{ident}:{msg['ts']}"


def _slack_in_scope(msg: dict, channels: list[str]) -> bool:
    if msg.get("mention"):
        return True
    wanted = set(channels)
    names = {c.strip().lstrip("#").lower() for c in channels if str(c).strip()}
    for v in (msg.get("channel"), msg.get("channel_id"), msg.get("name")):
        if not v:
            continue
        if v in wanted or str(v).strip().lstrip("#").lower() in names:
            return True
    return False


def last_slack_pull() -> str | None:
    path = tower_dir() / "slack_pulled_at"
    if not path.exists():
        return None
    text = path.read_text().strip()
    return text or None


def slack_events(cfg: dict, client, sorter, seen) -> list[dict]:
    """Pull mentions + configured channels once; silent marks seen and is kept nowhere."""
    channels = list(cfg.get("slack_channels") or [])
    mention = str(cfg.get("slack_mention") or "").strip()
    out = []
    for msg in client.pull(channels, oldest=last_slack_pull(), mention=mention or None):
        if not _slack_in_scope(msg, channels):
            continue  # only mentions and configured channels
        key = slack_key(msg)
        if key in seen.keys:
            continue
        if sort_slack(msg, sorter) == "silent":
            seen.add(key)
            continue
        label = msg.get("name") or msg["channel"]
        out.append({
            "key": key, "source": "slack", "urgent": False,
            "channel": label, "channel_id": msg.get("channel_id") or msg["channel"],
            "ts": msg["ts"],
            "text": f"slack · #{label}: {msg['text']}",
            "buttons": [],
        })
    return out


# ---------------------------------------------------------------- the owner's chat only

def from_owner(update: dict, chat_id: int) -> bool:
    """Telegram updates from any other chat are dropped before anything reads them."""
    msg = update.get("message") or (update.get("callback_query") or {}).get("message") or {}
    return (msg.get("chat") or {}).get("id") == chat_id


def handle_rule_tap(parts: list[str], cfg: dict) -> str | None:
    """Add (or undo) a Tower rule from a tap. Rules only ever append to rules.toml."""
    path = tower_dir() / "rules.toml"
    if len(parts) == 3 and parts[0] == "add" and parts[1] in RULE_KINDS and SAFE.match(parts[2]):
        if any(r["kind"] == parts[1] and r["value"] == parts[2] for r in read_rules(path)):
            return f"already muted: {parts[2]}"
        rid = append_rule(path, "add", parts[1], parts[2])
        return f"rule added: {parts[1]} {parts[2]} (undo: rule|cancel|{rid})"
    if len(parts) == 2 and parts[0] == "cancel" and SAFE.match(parts[1]):
        if parts[1] not in {r["id"] for r in read_rules(path)}:
            return "that rule is already gone"
        append_rule(path, "cancel", cancels=parts[1])
        return f"rule {parts[1]} removed"
    return None


def handle_update(update: dict, cfg: dict, run=subprocess.run) -> str | None:
    """A tap on a question button writes the owner's answer through `hub.py clarify answer`.
    Returns a reply, or None when the update is not the owner's or not a button we sent."""
    if not from_owner(update, cfg["chat_id"]):
        return None
    data = (update.get("callback_query") or {}).get("data", "")
    kind, *parts = data.split("|")
    if kind == "rule":
        return handle_rule_tap(parts, cfg)
    if kind != "ans" or len(parts) != 4 or not all(SAFE.match(x) for x in parts):
        return None
    slug, ticket, qid, idx = parts
    hub_root = Path(cfg.get("hub_root", "")).expanduser()
    path = next((Path(f) for pat in cfg.get("clarify_globs", []) for f in glob.glob(pat)
                 if Path(f).parent.parent.name == slug and Path(f).stem == ticket), None)
    qs = harness.parse_clarify(path) if path else []
    q = next((q for q in qs if q["id"] == qid and q.get("status") == "NEEDS-OWNER"), None)
    options = split_options(q.get("options", "")) if q else []
    if not q or not idx.isdigit() or int(idx) >= len(options):
        return f"{ticket} {qid}: already answered or no longer open"
    p = run([sys.executable, str(HUB), "clarify", "answer", slug, ticket, qid, "--answer", options[int(idx)],
             "--source", "owner via Tower", "--by", "owner"], cwd=hub_root, capture_output=True, text=True)
    return f"{ticket} {qid}: answered '{options[int(idx)]}'" if p.returncode == 0 else f"{ticket} {qid}: failed: {p.stdout.strip()}"


class Telegram:
    def __init__(self, service: str = "harness-tower"):
        self.token = os.environ.get("TOWER_BOT_TOKEN") or subprocess.run(
            ["security", "find-generic-password", "-s", service, "-w"], capture_output=True, text=True).stdout.strip()

    def call(self, method: str, **fields) -> dict:
        data = urllib.parse.urlencode({k: v for k, v in fields.items() if v is not None}).encode()
        with urllib.request.urlopen(f"https://api.telegram.org/bot{self.token}/{method}", data, timeout=40) as r:
            return json.load(r)

    def send(self, chat_id: int, text: str, buttons: list | None = None) -> None:
        markup = json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d}] for t, d in buttons]}) \
            if buttons else None
        self.call("sendMessage", chat_id=chat_id, text=text, reply_markup=markup)

    def updates(self, offset: int) -> list[dict]:
        return self.call("getUpdates", offset=offset, timeout=0).get("result", [])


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


def slack_due(cfg: dict, now: float | None = None) -> bool:
    """Slack pulls on its own cadence (default 15 minutes), not every Tower tick."""
    interval = int(cfg.get("slack_interval", 900))
    if interval <= 0:
        return True
    path = tower_dir() / "slack_pulled_at"
    if not path.exists():
        return True
    return (time.time() if now is None else now) - float(path.read_text().strip()) >= interval


def mark_slack_pulled(now: float | None = None) -> None:
    d = tower_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "slack_pulled_at").write_text(str(time.time() if now is None else now))


def run_pass(cfg: dict, sender, shadow: bool = True, slack=None, sorter=None,
             now: float | None = None) -> list[str]:
    """One check-once pass. Returns what was sent (or, in shadow mode, would have been)."""
    d, ledger = tower_dir(), home() / "autopilot" / "ledger.json"
    rules, seen, sent = read_rules(d / "rules.toml"), Seen(d / "seen.log"), []
    events = ledger_events(ledger) + clarify_events(cfg.get("clarify_globs", []))
    if slack is not None and slack_due(cfg, now):
        events = events + slack_events(cfg, slack, sorter or make_haiku_sorter(cfg), seen)
        mark_slack_pulled(now)
    for ev in events:
        if ev["key"] in seen.keys or muted(ev, rules) or not still_true(ev, ledger):
            continue
        if shadow:
            d.mkdir(parents=True, exist_ok=True)
            with (d / "shadow.log").open("a") as f:
                f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} would send: {ev['text']}\n")
        else:
            sender.send(cfg["chat_id"], ev["text"], ev.get("buttons"))
        seen.add(ev["key"])
        sent.append(ev["text"])
    return sent


def poll(cfg: dict, tg, offset: int) -> int:
    """Handle button taps. Anything from another chat is dropped; the offset moves past it either way."""
    for u in tg.updates(offset):
        offset = u["update_id"] + 1
        reply = handle_update(u, cfg)
        if reply:
            tg.send(cfg["chat_id"], reply)
    return offset


def should_open_slack(cfg: dict, token_lookup=None) -> bool:
    """Open a client for channels, a mention target, an env token, or a Keychain token."""
    if list(cfg.get("slack_channels") or []):
        return True
    if str(cfg.get("slack_mention") or "").strip():
        return True
    if os.environ.get("TOWER_SLACK_TOKEN"):
        return True
    lookup = keychain_slack_token if token_lookup is None else token_lookup
    return bool((lookup() or "").strip())


def load_config() -> dict:
    p = tower_dir() / "config.toml"
    cfg = {"chat_id": 0, "interval": 60, "shadow": True, "slack_channels": [], "slack_interval": 900,
           "slack_mention": "",
           "ai": {"haiku": {"cmd": "claude", "model": "haiku"}},
           **(tomllib.loads(p.read_text()) if p.exists() else {})}
    return cfg


def main(argv: list[str] | None = None, sender=None, slack=None, sorter=None,
         slack_factory=None, token_lookup=None) -> int:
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
    if slack is None and should_open_slack(cfg, token_lookup):
        slack = (slack_factory or Slack)()
    sorter = sorter or (make_haiku_sorter(cfg) if slack is not None else None)
    offset = 0
    while True:
        for line in run_pass(cfg, sender, shadow, slack=slack, sorter=sorter):
            print(("[shadow] " if shadow else "") + line)
        if not shadow:
            offset = poll(cfg, sender, offset)
        if a.once:
            return 0
        time.sleep(cfg["interval"])


if __name__ == "__main__":
    sys.exit(main())
