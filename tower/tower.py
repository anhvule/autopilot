#!/usr/bin/env python3
"""Tower: carries what needs the owner to their phone; Send-gated Slack is the only outward write.

  tower.py run [--once] [--shadow] | check | cost | rules [list | add <kind> <value> | remove <id>]

A blocked notice carries one button when a tap can answer it: one more Review round, or clear the wait. The tap
mints an Owner token and applies the verb at once (ADR 0007).

One `run` at a time: a second exits 2. Only the owner can tap or ask, and only in a private chat, where chat_id is
also the owner's user id. A tap is handled at most once, also across restarts. A Send tap made while Tower was off
is asked again, and so is a Send that may or may not have reached Slack.

State lives in ~/.harness/tower/ ($HARNESS_HOME): config.toml · rules.toml (append-only) · seen.log ·
shadow.log · cost.log · slack_pulled_at · tower.lock · updates.json (place in Telegram's stream) · run_asks/ ·
drafts/. It reads the Autopilot's ledger and never
writes it, and starts nothing without a tap. Slack my_work notices carry a drafted reply with Send /
Don't send (first outward write per ADR 0003: only a Send tap posts) plus a Run button that starts a
hub task; Linear new-work is notice-only (builds still need an Owner's edit). Slack mentions +
configured channels are pulled on a 15-minute cadence (keys are channel ids; search uses
`slack_mention`, not is:mention; history `oldest` is slack_pulled_at), sorted by Haiku into my_work or silent,
checked once and kept nowhere (no inbox). Every survivor goes: Tower rules (script) → check against
the real state → send or drop → remember in seen.log.

Shadow is the default. After ≥1 week of shadow.log traffic, run `tower.py cost` to review logged
estimates vs the write-up rates (~$0.004 quiet Haiku Slack check, ~$0.004 Haiku Slack draft,
~$0.05 Sonnet free-text reply), compare printed totals to Claude usage, then set shadow = false and
live_reviewed = true in config.toml for real Telegram sends.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks"))
import py311  # noqa: E402

py311.reexec()  # before any 3.11-only import (ADR 0004)

import argparse
import fcntl
import glob
import hashlib
import json
import re
import socket
import subprocess
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(PLUGIN / "skills" / "build" / "scripts"))
import core  # noqa: E402  (reads only: Tower writes a run folder only through `harness`, on a tap)
import keychain  # noqa: E402
import owner_token  # noqa: E402
import tracker  # noqa: E402
import verification  # noqa: E402
from markers import (  # noqa: E402
    TOWER_READONLY_TOOLS,
    TOWER_SESSION_MARKER,
    TOWER_SLACK_SEND_MARKER,
)

HARNESS = PLUGIN / "skills" / "build" / "scripts" / "harness.py"
HUB = PLUGIN / "skills" / "hub" / "scripts" / "hub.py"
TOWER_AGENT = PLUGIN / "agents" / "tower-answer.md"
RULE_KINDS = {"mute_repo", "mute_channel", "mute_keyword"}
SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
# Write-up unit costs (docs/plans/2026-11-autopilot-and-tower.md M3 Done when).
# Haiku Slack draft is NOT Sonnet reply — keep draft on its own Haiku-scale line.
WRITEUP_QUIET_SLACK_USD = 0.004
WRITEUP_SLACK_DRAFT_USD = 0.004
WRITEUP_REPLY_USD = 0.05  # Sonnet free-text only
COST_KIND_RATE = {
    "quiet_slack_check": WRITEUP_QUIET_SLACK_USD,
    "slack_draft": WRITEUP_SLACK_DRAFT_USD,
    "reply": WRITEUP_REPLY_USD,
}
SHADOW_WEEK_SECONDS = 7 * 24 * 3600
SHADOW_TS = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})")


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
URL_RE = re.compile(r"https?://\S+")


def autopilot_repos() -> dict:
    """Repo name → checkout path from Autopilot's machine config. Empty when unset."""
    path = home() / "autopilot" / "config.toml"
    if not path.exists():
        return {}
    return tomllib.loads(path.read_text()).get("repos") or {}


def handoff_verdict(repo_path: Path, tid: str) -> str:
    """Needs-you snippet from task/<T>/handoff.md. Empty when missing — never invents a verdict."""
    path = Path(repo_path) / "task" / tid / "handoff.md"
    if not path.exists():
        return ""
    needs = core.sections(path.read_text()).get("needs you", "").strip()
    if not needs:
        return ""
    return " ".join(line.strip() for line in needs.splitlines() if line.strip())


def delivered_text(tid: str, rec: dict, repos: dict | None = None) -> str:
    """PR-ready notice: title, handoff verdict, and link — omitting any piece that is missing."""
    detail = rec.get("detail", "")
    title = (rec.get("title") or "").strip()
    link = (m.group(0) if (m := URL_RE.search(detail)) else "")
    verdict = ""
    repo = rec.get("repo", "")
    repo_cfg = (repos if repos is not None else autopilot_repos()).get(repo) or {}
    if repo_cfg.get("path"):
        verdict = handoff_verdict(Path(repo_cfg["path"]).expanduser(), tid)
    parts = [p for p in (title, verdict, link) if p]
    return f"{NOTICE['delivered']} · {' · '.join(parts if parts else [detail or tid])}"


def ledger_events(ledger_path: Path, repos: dict | None = None) -> list[dict]:
    if not ledger_path.exists():
        return []
    repos = autopilot_repos() if repos is None else repos
    out = []
    for tid, rec in json.loads(ledger_path.read_text()).get("tickets", {}).items():
        if rec["status"] in NOTICE:
            detail = rec.get("detail", "")
            text = (delivered_text(tid, rec, repos) if rec["status"] == "delivered"
                    else f"{NOTICE[rec['status']]} · {detail or tid}")
            out.append({"key": f"ledger:{tid}:{rec['status']}:{hashlib.sha1(detail.encode()).hexdigest()[:8]}",
                        "source": "ledger", "urgent": rec["status"] == "blocked", "ticket": tid, "status": rec["status"], "repo": rec.get("repo", ""),
                        "text": text,
                        # a needs-you notice never carries a mute button; the quieter kinds propose one
                        "buttons": answer_buttons(tid, rec, repos) if rec["status"] == "blocked" else
                                   [] if not rec.get("repo") else
                                   [(f"Mute {rec['repo']}", f"rule|add|mute_repo|{rec['repo']}")]})
    return out


def waiting_run(tid: str, rec: dict, repos: dict) -> core.Run | None:
    """The run behind a ledger ticket, when its repo and run folder can be read."""
    path = Path((repos.get(rec.get("repo", "")) or {}).get("path") or "").expanduser()
    if not SAFE.match(tid) or not path.is_absolute() or not (path / "task" / tid / "state.yaml").exists():
        return None
    try:
        return core.Run(tid, path)
    except (core.Fail, core.Usage):
        return None


def answer_buttons(tid: str, rec: dict, repos: dict) -> list[tuple[str, str]]:
    """The one answer a tap can give to what the run waits for. The mark ties the button to that question."""
    run = waiting_run(tid, rec, repos)
    state = run.state() if run else {}
    if not state.get("waiting_reason") or state["waiting_reason"] not in rec.get("detail", ""):
        return []  # the run asks something newer than this notice says
    verb, label = owner_token.tappable(state)
    return [(label, f"own|{verb}|{tid}|{owner_token.question(state, verb)}")] if verb else []


def split_options(options: str) -> list[str]:
    return [o.strip() for o in re.split(r"\s*\|\s*|;\s*", options) if o.strip()]


def clarify_events(patterns: list[str]) -> list[dict]:
    """Questions the hub marked NEEDS-OWNER, as events with one button per option."""
    out = []
    for pattern in patterns:
        for f in sorted(glob.glob(pattern)):
            path, slug = Path(f), Path(f).parent.parent.name
            for q in core.parse_clarify(path):
                if q.get("status") != "NEEDS-OWNER":
                    continue
                opts = split_options(q.get("options", ""))
                out.append({"key": f"clarify:{slug}:{path.stem}:{q['id']}", "source": "clarify", "urgent": True, "path": f,
                            "ticket": path.stem, "qid": q["id"], "repo": "", "slug": slug,
                            "text": f"question · {path.stem} {q['id']}: {q.get('context', '')}",
                            "buttons": [(o, f"ans|{slug}|{path.stem}|{q['id']}|{i}") for i, o in enumerate(opts)]})
    return out


def still_true(event: dict, ledger_path: Path, *, slack=None, linear=None) -> bool:
    """Check against the real state just before sending: a stale event is dropped."""
    if event["source"] == "clarify":
        return any(q["id"] == event["qid"] and q.get("status") == "NEEDS-OWNER"
                   for q in core.parse_clarify(Path(event["path"])))
    if event["source"] == "ledger":
        rec = json.loads(ledger_path.read_text()).get("tickets", {}).get(event["ticket"], {})
        return rec.get("status") == event["status"]
    if event["source"] == "slack":
        return _slack_still_true(event, slack)
    if event["source"] == "linear":
        return _linear_still_true(event, linear)
    return True


def _slack_still_true(event: dict, slack) -> bool:
    """Re-fetch: message still exists, not deleted, and text still matches the pull."""
    if slack is None:
        return False
    channel = event.get("channel_id") or event.get("channel") or ""
    try:
        msg = slack.message(channel, event["ts"])
    except Exception:
        return False
    if not msg:
        return False
    if msg.get("subtype") in ("message_deleted", "tombstone") or msg.get("hidden"):
        return False
    want = event.get("msg_text")
    if want is not None and (msg.get("text") or "") != want:
        return False
    return True


def _linear_still_true(event: dict, linear) -> bool:
    """Re-fetch: issue still exists and is still unstarted/backlog notice fodder."""
    if linear is None:
        return False
    try:
        issue = linear.issue(event["ticket"])
    except Exception:
        return False
    if not issue:
        return False
    st = issue.get("state_type")
    if st is not None and st not in ("unstarted", "backlog"):
        return False
    return True


# ---------------------------------------------------------------- Slack check-once ingest

def record_cost(kind: str, usd: float | None = None, note: str = "") -> None:
    """Append one estimated cost line for the shadow-week review (cost.log).

    Prefer kind-only calls so rates stay single-sourced in COST_KIND_RATE.
    """
    if usd is None:
        if kind not in COST_KIND_RATE:
            raise ValueError(f"unknown cost kind {kind!r}")
        usd = COST_KIND_RATE[kind]
    d = tower_dir()
    d.mkdir(parents=True, exist_ok=True)
    extra = f" {note}" if note else ""
    with (d / "cost.log").open("a") as f:
        f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {kind} {usd:.6f}{extra}\n")


def live_sends_allowed(cfg: dict) -> bool:
    """Real Telegram sends only when shadow is off and the shadow-week review stamped live_reviewed."""
    return (not cfg.get("shadow", True)) and bool(cfg.get("live_reviewed"))


def _parse_shadow_span(path: Path) -> tuple[float, int]:
    """Return (span_seconds, would_send_count) from shadow.log timestamps."""
    if not path.exists():
        return 0.0, 0
    stamps, count = [], 0
    for line in path.read_text().splitlines():
        if "would send:" not in line:
            continue
        count += 1
        m = SHADOW_TS.match(line)
        if m:
            stamps.append(datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").timestamp())
    if len(stamps) < 2:
        return 0.0, count
    return max(stamps) - min(stamps), count


def _read_cost_counts(path: Path) -> dict[str, tuple[int, float]]:
    """Per-kind (count, sum_usd) from cost.log."""
    out: dict[str, tuple[int, float]] = {k: (0, 0.0) for k in COST_KIND_RATE}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        kind, raw = parts[1], parts[2]
        try:
            usd = float(raw)
        except ValueError:
            continue
        n, total = out.get(kind, (0, 0.0))
        out[kind] = (n + 1, total + usd)
    return out


def shadow_cost_review() -> dict:
    """Shadow-week gate + cost accounting review (not a tautological unit==constant check).

    Automated ready requires ≥7d shadow.log span with would-sends, at least one quiet Slack
    check logged, and Haiku drafts not billed as Sonnet `reply`. Printed totals are for the
    owner to compare against Claude usage; write-up rates are the reference budget, not a
    proof that recorded constants match themselves.
    """
    d = tower_dir()
    span, would = _parse_shadow_span(d / "shadow.log")
    counts = _read_cost_counts(d / "cost.log")
    quiet_n, quiet_usd = counts["quiet_slack_check"]
    draft_n, draft_usd = counts["slack_draft"]
    reply_n, reply_usd = counts["reply"]
    week_ok = span >= SHADOW_WEEK_SECONDS and would > 0
    writeup_budget = (
        quiet_n * WRITEUP_QUIET_SLACK_USD
        + draft_n * WRITEUP_SLACK_DRAFT_USD
        + reply_n * WRITEUP_REPLY_USD
    )
    logged_total = quiet_usd + draft_usd + reply_usd
    # Hygiene: quiet traffic logged; reply lines must be Sonnet-scale (not Haiku draft rates).
    reply_misbill = False
    if reply_n:
        reply_unit = reply_usd / reply_n
        if abs(reply_unit - WRITEUP_REPLY_USD) > 0.01:
            reply_misbill = True
    cost_ok = quiet_n >= 1 and not reply_misbill
    return {
        "shadow_days": span / 86400.0,
        "would_send_count": would,
        "quiet_checks": quiet_n,
        "slack_drafts": draft_n,
        "replies": reply_n,
        "est_quiet_usd": quiet_usd,
        "est_draft_usd": draft_usd,
        "est_reply_usd": reply_usd,
        "logged_total_usd": logged_total,
        "writeup_budget_usd": writeup_budget,
        "writeup_quiet_usd": WRITEUP_QUIET_SLACK_USD,
        "writeup_draft_usd": WRITEUP_SLACK_DRAFT_USD,
        "writeup_reply_usd": WRITEUP_REPLY_USD,
        "week_ok": week_ok,
        "cost_ok": cost_ok,
        "ready": week_ok and cost_ok,
    }


def format_cost_review(review: dict) -> str:
    lines = [
        f"shadow span: {review['shadow_days']:.1f} days "
        f"({review['would_send_count']} would-send lines)",
        f"quiet Slack checks (Haiku sort): {review['quiet_checks']} · "
        f"est ${review['est_quiet_usd']:.4f} "
        f"(write-up ${review['writeup_quiet_usd']:.3f}/check)",
        f"Slack drafts (Haiku): {review['slack_drafts']} · "
        f"est ${review['est_draft_usd']:.4f} "
        f"(write-up ${review['writeup_draft_usd']:.3f}/draft)",
        f"free-text replies (Sonnet): {review['replies']} · "
        f"est ${review['est_reply_usd']:.4f} "
        f"(write-up ${review['writeup_reply_usd']:.2f}/reply)",
        f"logged total ${review['logged_total_usd']:.4f} · "
        f"write-up budget ${review['writeup_budget_usd']:.4f} "
        f"(compare both to Claude usage for the week)",
        f"week_ok={review['week_ok']} cost_ok={review['cost_ok']} ready={review['ready']}",
        "gate: ≥7d shadow + quiet checks logged + drafts not billed as Sonnet reply",
    ]
    if review["ready"]:
        lines.append(
            "ready for live: set shadow = false and live_reviewed = true in "
            "~/.harness/tower/config.toml")
    else:
        lines.append(
            "not ready: keep shadow = true until a full week of shadow.log and a cost check pass")
    return "\n".join(lines)


def sort_slack(msg: dict, sorter) -> str:
    """Haiku sorts each Slack message into 'my_work' or 'silent' before any send path."""
    label = sorter(msg)
    if label not in ("my_work", "silent"):
        raise ValueError(f"slack sort must be my_work or silent, got {label!r}")
    record_cost("quiet_slack_check")
    return label


def _haiku_cli(cfg: dict, prompt: str, run=subprocess.run) -> str:
    """Shared Haiku one-shot invoke for sorter and Slack reply drafter."""
    ai = ((cfg.get("ai") or {}).get("haiku") or {})
    cmd, model = ai.get("cmd", "claude"), ai.get("model", "haiku")
    p = run([cmd, "--model", model, "-p", prompt], capture_output=True, text=True, timeout=60)
    return (p.stdout or "").strip() if p.returncode == 0 else ""


def make_haiku_sorter(cfg: dict, run=subprocess.run):
    """Shell out to the configured Haiku CLI; reply must be my_work or silent."""

    def sorter(msg: dict) -> str:
        prompt = ("Classify this Slack message for the owner. "
                  "Reply with exactly one token: my_work or silent.\n"
                  "my_work = needs the owner's attention or action. silent = noise.\n\n"
                  f"Message:\n{msg.get('text', '')}")
        out = _haiku_cli(cfg, prompt, run).lower()
        line = out.splitlines()[0].strip() if out else ""
        parts = [w.strip(".,!:;") for w in line.replace("-", " ").replace("_", " ").split()]
        return "my_work" if parts[:2] == ["my", "work"] or parts[:1] == ["mywork"] else "silent"

    return sorter


_CHANNEL_ID = re.compile(r"^[CGD][A-Z0-9]{8,}$")
_CHANNEL_MISS = ("channel_not_found", "not_in_channel", "is_archived")
_USER_ID = re.compile(r"[UW][A-Z0-9]+")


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


SLACK_SERVICE = "harness-tower-slack"  # the Keychain entry


class SlackRefused(RuntimeError):
    """Slack answered, and the answer was no."""


# Slack's own words for these: part of the call may have gone through
_SLACK_UNSURE = {"fatal_error", "internal_error", "request_timeout", "service_unavailable"}


def surely_not_posted(e: Exception) -> bool:
    """True when this error proves that Slack did not take the post. A timeout or a lost answer proves nothing."""
    if isinstance(e, SlackRefused):
        return str(e).rsplit(": ", 1)[-1] not in _SLACK_UNSURE
    if isinstance(e, urllib.error.HTTPError):
        return 400 <= e.code < 500 and e.code != 408
    if isinstance(e, urllib.error.URLError):  # never connected
        return isinstance(e.reason, (socket.gaierror, ConnectionRefusedError))
    return False


class Slack:
    """Slack client: pull mentions + channel history keyed by channel id; post only after Send."""

    def __init__(self, token: str | None = None, service: str = SLACK_SERVICE):
        self.token = token or os.environ.get("TOWER_SLACK_TOKEN") or keychain.secret(service)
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
            raise SlackRefused(f"slack {method}: {body.get('error', 'unknown')}")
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

    def post(self, channel: str, text: str, thread_ts: str | None = None) -> dict:
        """Outward write — refused unless an owner Send tap has armed the gate."""
        require_slack_send_armed()
        return self.call("chat.postMessage", channel=channel, text=text, thread_ts=thread_ts)

    def message(self, channel: str, ts: str) -> dict | None:
        """Re-fetch one message for still_true (exists / not deleted / text match)."""
        body = self.call("conversations.history", channel=channel, latest=ts, oldest=ts,
                         inclusive="true", limit="1")
        msgs = body.get("messages") or []
        return msgs[0] if msgs else None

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
        """Display name for an id. A failed list aborts the pull so mute-by-name can still apply."""
        self._ensure_directory()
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


def _write_json(path: Path, payload: dict) -> None:
    """Replace the file whole and on disk, so a crash leaves the old text or the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w") as f:
        f.write(json.dumps(payload))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _store_json(subdir: str, payload: dict) -> str:
    """Persist a small JSON blob under tower/<subdir>/<id>.json; id is SAFE for Telegram.

    The id comes from the content, so an existing file is the same thing, and keeps what was added to it since."""
    rid = hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:8]
    path = tower_dir() / subdir / f"{rid}.json"
    if not path.exists():
        _write_json(path, payload)
    return rid


def _load_json(subdir: str, rid: str) -> dict | None:
    if not SAFE.match(rid):
        return None
    path = tower_dir() / subdir / f"{rid}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def store_run_ask(payload: dict) -> str:
    """Persist Slack ask text under a short SAFE id (Telegram callback_data is tiny)."""
    return _store_json("run_asks", payload)


def load_run_ask(rid: str) -> dict | None:
    return _load_json("run_asks", rid)


def store_draft(payload: dict) -> str:
    """Persist a drafted Slack reply under a short SAFE id until Send / Don't send."""
    return _store_json("drafts", payload)


def load_draft(did: str) -> dict | None:
    """A draft that can still be sent or dropped. A posted one stays on disk, so that it never counts as new."""
    draft = _load_json("drafts", did)
    return None if draft and draft.get("posted") else draft


def save_draft(did: str, draft: dict) -> None:
    _write_json(tower_dir() / "drafts" / f"{did}.json", draft)


def drop_draft(did: str) -> None:
    if not SAFE.match(did):
        return
    path = tower_dir() / "drafts" / f"{did}.json"
    if path.exists():
        path.unlink()


def arm_slack_send() -> Path:
    """Arm the one-shot Slack write gate for the duration of an owner Send."""
    d = tower_dir() / "sessions" / "slack-send"
    d.mkdir(parents=True, exist_ok=True)
    (d / TOWER_SLACK_SEND_MARKER).write_text("armed\n")
    return d


def disarm_slack_send(session: Path) -> None:
    marker = session / TOWER_SLACK_SEND_MARKER
    if marker.exists():
        marker.unlink()


def slack_send_armed() -> bool:
    """True while an owner Send tap has armed the outward Slack write gate."""
    if os.environ.get("HARNESS_TOWER_SLACK_SEND") == "1":
        return True
    return (tower_dir() / "sessions" / "slack-send" / TOWER_SLACK_SEND_MARKER).exists()


def require_slack_send_armed() -> None:
    """Refuse any Slack post unless the owner Send gate is armed (ADR 0003)."""
    if not slack_send_armed():
        raise RuntimeError("Slack post refused without an owner Send tap")


def slug_from_ask(text: str) -> str:
    """Kebab slug ≤4 words for hub new; falls back when the ask has no usable words.

    Hub rejects slugs that embed tracker ids (ENG-123). Digit-only tokens are dropped so
    "please fix ENG-123 flaky" becomes please-fix-eng-flaky, not please-fix-eng-123.
    """
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if not w.isdigit()][:4]
    return "-".join(words) or "slack-ask"


def draft_slack_reply(msg: dict, drafter) -> str:
    """Produce a short reply draft for a my_work Slack message; records Haiku draft cost."""
    text = (drafter(msg) or "").strip()
    if not text:
        text = "Thanks — looking into this."
    record_cost("slack_draft")
    return text


def make_reply_drafter(cfg: dict, run=subprocess.run):
    """Shell out to Haiku for a short Slack reply draft the owner can Send or drop."""

    def drafter(msg: dict) -> str:
        prompt = ("Draft a short Slack reply the owner can send. "
                  "Plain text only, under 500 characters, no greeting padding.\n\n"
                  f"Message:\n{msg.get('text', '')}")
        return _haiku_cli(cfg, prompt, run)

    return drafter


def slack_events(cfg: dict, client, sorter, seen, drafter=None) -> list[dict]:
    """Pull mentions + configured channels once; silent marks seen and is kept nowhere.

    my_work events carry a drafted reply with Send / Don't send, plus Run for a hub task.
    """
    channels = list(cfg.get("slack_channels") or [])
    mention = str(cfg.get("slack_mention") or "").strip()
    draft_fn = drafter or make_reply_drafter(cfg)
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
        ident = msg.get("channel_id") or msg["channel"]
        label = msg.get("name") or msg["channel"]
        rid = store_run_ask({"channel": ident, "ts": msg["ts"], "text": msg.get("text", "")})
        draft = draft_slack_reply(msg, draft_fn)
        did = store_draft({"channel": ident, "ts": msg["ts"], "draft": draft})
        out.append({
            "key": key, "source": "slack", "urgent": False,
            "channel": label, "channel_id": ident, "ts": msg["ts"],
            "msg_text": msg.get("text", ""),
            "text": f"slack · #{label}: {msg['text']}\n---\ndraft: {draft}",
            "buttons": [
                ("Send", f"send|{did}"),
                ("Don't send", f"nosend|{did}"),
                ("Run", f"run|{rid}"),
            ],
        })
    return out


# ---------------------------------------------------------------- Linear new-work notices (no Run)

def linear_events(client, seen) -> list[dict]:
    """Notice-only new-work events. Never attach a Run button — builds need an Owner's edit."""
    out = []
    for t in client.pull():
        tid = t["id"]
        key = f"linear:{tid}"
        if key in seen.keys:
            continue
        title = (t.get("title") or "").strip()
        out.append({
            "key": key, "source": "linear", "urgent": False,
            "ticket": tid, "repo": "",
            "text": f"new work · {tid}: {title}" if title else f"new work · {tid}",
            "buttons": [],
        })
    return out


class LinearNotice(tracker.Linear):
    """Read-only Linear pull for Tower notices. Never claims, dispatches, or marks started."""

    def pull(self) -> list[dict]:
        """Assigned unstarted/backlog tickets as notice fodder — not Autopilot candidates."""
        owner = os.environ.get("TOWER_LINEAR_OWNER", "")
        if not owner:
            return []
        data = self.q(
            """query($o:ID!){ issues(filter:{assignee:{id:{eq:$o}},
               state:{type:{in:["unstarted","backlog"]}}}){
               nodes{ identifier title state{type} } } }""", {"o": owner})
        return [{"id": n["identifier"], "title": n.get("title") or "",
                 "state_type": (n.get("state") or {}).get("type")}
                for n in (data.get("issues") or {}).get("nodes") or []]

    def issue(self, tid: str) -> dict | None:
        """Re-fetch one issue for still_true (exists + still unstarted/backlog)."""
        data = self.q(
            """query($id:String!){ issues(filter:{identifier:{eq:$id}}, first:1){
               nodes{ identifier title state{type} } } }""", {"id": tid})
        nodes = (data.get("issues") or {}).get("nodes") or []
        if not nodes:
            return None
        n = nodes[0]
        return {"id": n["identifier"], "title": n.get("title") or "",
                "state_type": (n.get("state") or {}).get("type")}


# ---------------------------------------------------------------- the owner's chat only

def from_owner(update: dict, chat_id: int) -> bool:
    """The owner sent it, in the owner's chat. Anything else is dropped before anything reads it.

    Tower knows the owner by chat_id alone. That is a user id only in a private chat, so in a group (a
    negative id) nobody counts."""
    tap = update.get("callback_query")
    said = tap if tap is not None else update.get("message") or {}
    chat = ((tap.get("message") if tap is not None else said) or {}).get("chat") or {}
    return chat_id > 0 and chat.get("id") == chat_id and (said.get("from") or {}).get("id") == chat_id


class Ask(str):
    """A reply that carries buttons."""

    buttons: list[tuple[str, str]] = []

    @classmethod
    def of(cls, text: str, *buttons: tuple[str, str]) -> "Ask":
        ask = cls(text)
        ask.buttons = list(buttons)
        return ask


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


def free_text_session() -> Path:
    """Cwd marker so the Tower guard can refuse writes and outbound tools for this agent."""
    d = tower_dir() / "sessions" / "free-text"
    d.mkdir(parents=True, exist_ok=True)
    (d / TOWER_SESSION_MARKER).write_text("readonly\n")
    return d


def _tower_agent_prompt() -> str:
    """Body of agents/tower-answer.md (frontmatter stripped) for --agents."""
    if not TOWER_AGENT.exists():
        return ("You answer one free-text question from the owner's phone. "
                "Keep the reply short. You are read-only.")
    raw = TOWER_AGENT.read_text()
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            return parts[2].strip()
    return raw.strip()


def ask_sonnet(text: str, cfg: dict, run=subprocess.run) -> str:
    """One-shot read-only Sonnet *agent* session (tools: Read/Grep/Glob only).

    Uses --agent/--agents/--tools so this is a real tool-using session, not a bare
    `claude -p` paste of the prompt. HARNESS_TOWER=1 + .tower-session mark the cwd so
    the Tower guard still refuses every write and outbound action.
    """
    session = free_text_session()
    cmd = ((cfg.get("ai") or {}).get("claude") or {}).get("cmd") or "claude"
    model = ((cfg.get("ai") or {}).get("claude") or {}).get("model") or "claude-sonnet-5-5"
    prompt = (f"Owner question: {text}\n\n"
              "Reply with a short answer the owner can read on their phone.")
    agents = {
        "tower-answer": {
            "description": "Read-only Tower free-text answers for the owner's phone",
            "prompt": _tower_agent_prompt(),
            "tools": list(TOWER_READONLY_TOOLS),
        }
    }
    env = {**os.environ, "HARNESS_TOWER": "1"}
    argv = [
        cmd, "-p", prompt, "--model", model,
        "--agents", json.dumps(agents),
        "--agent", "tower-answer",
        "--tools", ",".join(TOWER_READONLY_TOOLS),
        "--add-dir", str(PLUGIN),
        "--add-dir", str(home()),
        "--output-format", "text",
    ]
    p = run(argv, cwd=session, env=env, capture_output=True, text=True)
    out = (p.stdout or "").strip()
    if p.returncode == 0 and out:
        record_cost("reply")
        return out
    err = (p.stderr or p.stdout or "").strip() or f"exit {p.returncode}"
    return f"(no answer: {err})"


def handle_run_tap(parts: list[str], cfg: dict, run=subprocess.run) -> str | None:
    """Start a hub task from a Slack Run tap. Never starts a build run."""
    if len(parts) != 1 or not SAFE.match(parts[0]):
        return None
    ask = load_run_ask(parts[0])
    if not ask:
        return None
    hub_root = Path(cfg.get("hub_root", "")).expanduser()
    if not hub_root or not (hub_root / "hub.toml").exists():
        return "hub task failed: hub_root is missing or has no hub.toml"
    text = (ask.get("text") or "").strip()
    if not text:
        return "hub task failed: empty ask"
    slug = slug_from_ask(text)
    # hub new takes the ask as trailing words (or --ask-file); never /harness:build
    p = run([sys.executable, str(HUB), "new", slug, "--kind", "investigate", text],
            cwd=hub_root, capture_output=True, text=True)
    if p.returncode == 0:
        return f"hub task started: {slug}"
    err = (p.stdout or p.stderr or "").strip() or f"exit {p.returncode}"
    return f"hub task failed: {err}"


def handle_answer_tap(parts: list[str], run=subprocess.run) -> str | None:
    """Mint an Owner token and apply its verb at once. The tap must answer an open question."""
    if len(parts) != 3 or not all(SAFE.match(x) for x in parts):
        return None
    verb, tid, asked = parts
    ledger = home() / "autopilot" / "ledger.json"
    rec = json.loads(ledger.read_text()).get("tickets", {}).get(tid, {}) if ledger.exists() else {}
    r = waiting_run(tid, rec, autopilot_repos())
    state = r.state() if r else {}
    if owner_token.tappable(state)[0] != verb or owner_token.question(state, verb) != asked:
        return f"{tid}: already answered or no longer open"
    try:
        token = owner_token.mint(r, verb, {"words": "tapped in Tower"}, "tower")
    except (core.Fail, core.Usage) as e:
        return f"{tid}: failed: {e}"
    command = ["wait", tid, "clear"] if verb == owner_token.CLEAR else ["owner", tid, verb]
    p = run([sys.executable, str(HARNESS), *command], cwd=r.main, capture_output=True, text=True)
    if p.returncode:
        verification.spend(r.main, token)  # the tap is over, so nothing may use its token later
        return f"{tid}: failed: {(p.stdout or p.stderr or '').strip()}"
    return f"{tid}: {'one more round allowed' if verb == 'another-round' else 'wait cleared'}"


def in_doubt(did: str, draft: dict) -> Ask:
    """Ask about a post that Slack may have. The button names the attempt, so it answers for that one only."""
    return Ask.of(f"this reply may already be in Slack: Tower lost track while posting it to #{draft['channel']}. "
                  f"Look at the thread first.\n---\n{draft['draft']}",
                  ("Send again", f"resend|{did}|{draft['attempt']}"), ("Drop", f"nosend|{did}"))


def handle_send_tap(parts: list[str], slack, late: bool = False) -> str | None:
    """Post the drafted Slack reply. The only path that may write outward to Slack.

    `parts` is the draft, and from "Send again" also the attempt in doubt. The draft is marked before the post, so
    after a crash the mark says that Slack may have it. `late`: the tap was made while Tower was off."""
    if slack is None or len(parts) not in (1, 2) or not all(SAFE.match(x) for x in parts):
        return None
    did = parts[0]
    draft = load_draft(did)
    if not draft:
        return "draft already gone"
    text = (draft.get("draft") or "").strip()
    channel = draft.get("channel") or ""
    if not text or not channel:
        drop_draft(did)
        return "draft already gone"
    if draft.get("sending") and (late or parts[1:] != [str(draft["attempt"])]):
        return in_doubt(did, draft)
    if late:
        return Ask.of(f"not sent: Tower was off when you tapped Send. Tap again to post to #{channel}.\n---\n{text}",
                      ("Send", f"send|{did}"), ("Don't send", f"nosend|{did}"))
    draft.update(sending=True, attempt=draft.get("attempt", 0) + 1)
    draft.pop("asked", None)
    save_draft(did, draft)
    session = arm_slack_send()
    try:
        slack.post(channel, text, thread_ts=draft.get("ts"))
    except Exception as e:
        if not surely_not_posted(e):
            return in_doubt(did, draft)
        save_draft(did, {**draft, "sending": False})  # keep the draft so the owner can retry
        return f"send failed: {e}"
    finally:
        disarm_slack_send(session)
    save_draft(did, {**draft, "sending": False, "posted": True})
    return f"sent to #{channel}"


def handle_nosend_tap(parts: list[str]) -> str | None:
    """Drop a drafted Slack reply without posting."""
    if len(parts) != 1 or not SAFE.match(parts[0]):
        return None
    did = parts[0]
    if not load_draft(did):
        return "draft already gone"
    drop_draft(did)
    return "draft dropped"


def handle_update(update: dict, cfg: dict, run=subprocess.run, ask=None, slack=None,
                  late: bool = False) -> str | None:
    """Button taps write clarify answers, answer a run's wait, Send/Don't send drafts, or start hub tasks;
    free-text goes to a read-only Sonnet agent.
    Returns a reply, or None when the update is not the owner's or not something we handle."""
    if not from_owner(update, cfg["chat_id"]):
        return None
    if update.get("callback_query") is not None:
        data = (update.get("callback_query") or {}).get("data", "")
        kind, *parts = data.split("|")
        if kind == "rule":
            return handle_rule_tap(parts, cfg)
        if kind == "run":
            return handle_run_tap(parts, cfg, run)
        if (kind, len(parts)) in (("send", 1), ("resend", 2)):
            return handle_send_tap(parts, slack, late)
        if kind == "own":
            return handle_answer_tap(parts, run)
        if kind == "nosend":
            return handle_nosend_tap(parts)
        if kind != "ans" or len(parts) != 4 or not all(SAFE.match(x) for x in parts):
            return None
        slug, ticket, qid, idx = parts
        hub_root = Path(cfg.get("hub_root", "")).expanduser()
        path = next((Path(f) for pat in cfg.get("clarify_globs", []) for f in glob.glob(pat)
                     if Path(f).parent.parent.name == slug and Path(f).stem == ticket), None)
        qs = core.parse_clarify(path) if path else []
        q = next((q for q in qs if q["id"] == qid and q.get("status") == "NEEDS-OWNER"), None)
        options = split_options(q.get("options", "")) if q else []
        if not q or not idx.isdigit() or int(idx) >= len(options):
            return f"{ticket} {qid}: already answered or no longer open"
        p = run([sys.executable, str(HUB), "clarify", "answer", slug, ticket, qid, "--answer", options[int(idx)],
                 "--source", "owner via Tower", "--by", "owner"], cwd=hub_root, capture_output=True, text=True)
        return f"{ticket} {qid}: answered '{options[int(idx)]}'" if p.returncode == 0 else f"{ticket} {qid}: failed: {p.stdout.strip()}"
    text = ((update.get("message") or {}).get("text") or "").strip()
    if not text:
        return None
    return (ask or ask_sonnet)(text, cfg)


class Telegram:
    def __init__(self, service: str = "harness-tower"):
        self.token = os.environ.get("TOWER_BOT_TOKEN") or keychain.secret(service)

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
             linear=None, drafter=None, now: float | None = None) -> list[str]:
    """One check-once pass. Returns what was sent (or, in shadow mode, would have been)."""
    d, ledger = tower_dir(), home() / "autopilot" / "ledger.json"
    rules, seen, sent = read_rules(d / "rules.toml"), Seen(d / "seen.log"), []
    events = ledger_events(ledger) + clarify_events(cfg.get("clarify_globs", []))
    if slack is not None and slack_due(cfg, now):
        events = events + slack_events(cfg, slack, sorter or make_haiku_sorter(cfg), seen,
                                       drafter=drafter)
        mark_slack_pulled(now)
    if linear is not None:
        events = events + linear_events(linear, seen)
    for ev in events:
        if ev["key"] in seen.keys or muted(ev, rules) or not still_true(
                ev, ledger, slack=slack, linear=linear):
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


# Telegram drops what nobody fetched after a day. It may start again from any number after a quiet week, so an older
# place would skip new taps, and has nothing left to protect.
PLACE_KEPT = 2 * 24 * 3600
LATE_AFTER = 15 * 60  # no poll for this long past the interval: the Mac slept, which is as good as off


class Taps:
    """The owner's taps and messages: each is handled at most once, also across restarts."""

    def __init__(self, cfg: dict, tg, slack=None, clock=time.time):
        self.cfg, self.tg, self.slack, self.clock = cfg, tg, slack, clock
        self.path = tower_dir() / "updates.json"
        self.place = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.polled_at: float | None = None

    def say(self, reply: str) -> None:
        self.tg.send(self.cfg["chat_id"], reply, getattr(reply, "buttons", None))

    def move(self, **place) -> None:
        self.place.update(place)
        _write_json(self.path, self.place)

    def offset(self) -> int:
        return self.place["offset"] if self.clock() - self.place.get("at", 0) < PLACE_KEPT else 0

    def recover(self) -> None:
        """Once at the start: ask about each post the last Tower left in doubt, and own up to a tap it dropped."""
        disarm_slack_send(tower_dir() / "sessions" / "slack-send")
        asked = False
        for path in sorted((tower_dir() / "drafts").glob("*.json")):
            draft = load_draft(path.stem)
            if draft and draft.get("sending") and not draft.get("asked"):
                self.say(in_doubt(path.stem, draft))
                save_draft(path.stem, {**draft, "asked": True})
                asked = True
        if self.place.get("open"):
            if not asked:
                self.say("Tower stopped while it handled your last tap or message. "
                         "If you got no answer to it, send it again.")
            self.move(open=False)

    def poll(self) -> None:
        """Handle what waits. The place is saved before each one, so a crash drops that one and never repeats it.

        Telegram does not say when a tap was made. What waits at the first poll, or after a long gap, is late."""
        now = self.clock()
        late = self.polled_at is None or now - self.polled_at > LATE_AFTER + self.cfg.get("interval", 60)
        while updates := self.tg.updates(self.offset()):
            for u in updates:
                self.move(offset=u["update_id"] + 1, at=self.clock(), open=from_owner(u, self.cfg["chat_id"]))
                reply = handle_update(u, self.cfg, slack=self.slack, late=late)
                if reply:
                    self.say(reply)
                if self.place["open"]:
                    self.move(open=False)
            if not late:
                break  # a long queue is late to its end; otherwise the next pass takes the rest
        self.polled_at = self.clock()


def should_open_slack(cfg: dict, token_lookup=None) -> bool:
    """Open a client for channels, a mention target, an env token, or a Keychain token."""
    if list(cfg.get("slack_channels") or []):
        return True
    if str(cfg.get("slack_mention") or "").strip():
        return True
    if os.environ.get("TOWER_SLACK_TOKEN"):
        return True
    token = keychain.secret(SLACK_SERVICE) if token_lookup is None else token_lookup()
    return bool((token or "").strip())


def load_config() -> dict:
    p = tower_dir() / "config.toml"
    cfg = {"chat_id": 0, "interval": 60, "shadow": True, "live_reviewed": False,
           "slack_channels": [], "slack_interval": 900, "slack_mention": "",
           "ai": {"haiku": {"cmd": "claude", "model": "haiku"},
                  "claude": {"cmd": "claude", "model": "claude-sonnet-5-5"}},
           **(tomllib.loads(p.read_text()) if p.exists() else {})}
    return cfg


def main(argv: list[str] | None = None, sender=None, slack=None, sorter=None,
         linear=None, drafter=None, slack_factory=None, token_lookup=None) -> int:
    p = argparse.ArgumentParser(prog="tower.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("run")
    s.add_argument("--once", action="store_true")
    s.add_argument("--shadow", action="store_true", help="log what would be sent; send nothing")
    sub.add_parser("check")
    sub.add_parser("cost", help="shadow-week span + cost vs write-up; gate for live sends")
    s = sub.add_parser("rules")
    s.add_argument("action", nargs="?", default="list", choices=["list", "add", "remove"])
    s.add_argument("arg", nargs="*")
    a = p.parse_args(argv)
    cfg = load_config()

    if a.cmd == "check":
        problems = [] if cfg["chat_id"] else ["config: chat_id (the owner's Telegram chat) is empty"]
        problems += [] if os.environ.get("TOWER_BOT_TOKEN") or Telegram().token else ["no bot token in the Keychain"]
        if cfg.get("shadow", True):
            problems.append("mode: shadow (default) — Telegram sends are logged to shadow.log only")
        elif not cfg.get("live_reviewed"):
            problems.append("mode: shadow=false but live_reviewed is not set — run stays shadowed until review")
        else:
            problems.append("mode: live (shadow=false, live_reviewed=true)")
        if cfg["chat_id"] < 0:
            problems.append("taps: off — chat_id is a group, where Tower cannot tell who tapped. Notices still go out; "
                            "for taps, set chat_id to your private chat with the bot")
        # mode and taps lines are informational; only chat_id/token count as failures
        hard = [x for x in problems if not x.startswith(("mode:", "taps:"))]
        print("\n".join(problems) or "OK")
        return 1 if hard else 0
    if a.cmd == "cost":
        review = shadow_cost_review()
        print(format_cost_review(review))
        return 0 if review["ready"] else 1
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

    # --shadow forces shadow. Live needs shadow=false AND live_reviewed=true (post cost review).
    if a.shadow:
        shadow = True
    elif cfg.get("shadow", True):
        shadow = True
    elif live_sends_allowed({**cfg, "shadow": False}):
        shadow = False
    else:
        print("refusing live sends: run a shadow week, then `tower.py cost`, then set "
              "shadow = false and live_reviewed = true in ~/.harness/tower/config.toml",
              file=sys.stderr)
        return 1
    tower_dir().mkdir(parents=True, exist_ok=True)
    with (tower_dir() / "tower.lock").open("w") as lock:  # held until this process ends
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("another tower is running", file=sys.stderr)
            return 2
        sender = sender or (None if shadow else Telegram())
        if slack is None and should_open_slack(cfg, token_lookup):
            slack = (slack_factory or Slack)()
        if linear is None and (cfg.get("linear_notices") or os.environ.get("TOWER_LINEAR_OWNER")):
            linear = LinearNotice()
        sorter = sorter or (make_haiku_sorter(cfg) if slack is not None else None)
        drafter = drafter or (make_reply_drafter(cfg) if slack is not None else None)
        taps = None if shadow else Taps(cfg, sender, slack)
        if taps:
            taps.recover()
        while True:
            for line in run_pass(cfg, sender, shadow, slack=slack, sorter=sorter,
                                 linear=linear, drafter=drafter):
                print(("[shadow] " if shadow else "") + line)
            if taps:
                taps.poll()
            if a.once:
                return 0
            time.sleep(cfg["interval"])


if __name__ == "__main__":
    sys.exit(main())
