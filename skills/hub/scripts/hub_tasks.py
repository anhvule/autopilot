"""The hub on disk: its registry, a task's folder, journal and decisions. `hub.py` and `spec.py` share it."""
from __future__ import annotations

import datetime as dt
import re
import tomllib
from pathlib import Path

import bootstrap
import core


class Hub:
    def __init__(self, start: Path | None = None):
        start = (start or Path.cwd()).resolve()
        for d in (start, *start.parents):
            if (d / "hub.toml").exists():
                self.root = d
                break
        else:
            raise core.Usage("not inside a hub (no hub.toml): run `hub.py init <path>` first")
        with (self.root / "hub.toml").open("rb") as f:
            self.cfg = tomllib.load(f)
        self.cfg.setdefault("repos", {})

    @property
    def tasks(self) -> Path:
        return self.root / "tasks"

    def repo(self, name: str) -> dict:
        if name not in self.cfg["repos"]:
            raise core.Usage(f"no repo '{name}' in hub.toml (have: {', '.join(self.cfg['repos']) or 'none'})")
        return self.cfg["repos"][name]

    def save(self) -> None:
        write_registry(self.root / "hub.toml", self.cfg)

    def task(self, slug: str) -> Path:
        d = self.tasks / slug
        if not (d / "state.yaml").exists():
            raise core.Usage(f"no task {slug}")
        return d


def write_registry(path: Path, cfg: dict) -> None:
    out = ["# hub.toml — the repo registry. One [repos.<name>] table per repo; read its row before working there.", ""]
    for section, values in cfg.items():
        if section == "repos":
            continue
        out.append(f"[{section}]")
        out += [f"{k} = {bootstrap.toml_value(v)}" for k, v in values.items()]
        out.append("")
    for name, row in cfg.get("repos", {}).items():
        out.append(f"[repos.{name}]")
        out += [f"{k} = {bootstrap.toml_value(v)}" for k, v in row.items()]
        out.append("")
    path.write_text("\n".join(out))


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def journal(task: Path, kind: str, text: str) -> None:
    with (task / "journal.md").open("a") as f:
        f.write(f"- {now()} **{kind}** {text}\n")


def add_decision(d: Path, text: str, source: str) -> int:
    if not source:
        raise core.Fail("every decision row is sourced: `owner <date>`, a doc section, or repo:path:line@sha")
    path = d / "DECISIONS.md"
    n = 1 + len(re.findall(r"(?m)^\| \d+ \|", path.read_text()))
    with path.open("a") as f:
        f.write(f"| {n} | {text.replace('|', '/')} | {source.replace('|', '/')} | {dt.date.today()} |\n")
    journal(d, "decided", f"DECISIONS #{n}: {text}")
    return n
