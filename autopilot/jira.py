"""The Autopilot's side of Jira: its issues as the tickets the ready checks and `contract_text` read, and its one write."""
from __future__ import annotations

from datetime import datetime, timezone

import tracker
import trigger

STATE_TYPES = {"new": "unstarted", "indeterminate": "started", "done": "completed"}  # Jira's status categories


class Jira(tracker.Jira):
    """The shared client plus the Autopilot's own reads, and its one write."""

    FIELDS = "summary,description,status,assignee,creator,created,project,issuelinks"

    def candidates(self, owner: str) -> list[dict]:
        """The owner's issues in "To Do" and "In Progress" that carry a marker, subtasks too, the oldest first.

        The search can be behind the issues, so it only finds them, and each is then read by itself. Its text beside a
        newer changelog could give somebody else's words the owner's name.
        """
        query = {"jql": f'assignee = "{owner}" AND statusCategory in ("To Do", "In Progress") ORDER BY created ASC',
                 "fields": "description", "maxResults": 100}
        keys = []
        while True:
            page = self.get("search", "jql", **query)
            if page is None:
                raise RuntimeError("Jira has no search at this address")
            keys += [found["key"] for found in page["issues"] if trigger.parse_notes(text(found["fields"].get("description"))).get("agent")]
            if not page.get("nextPageToken"):
                break
            query["nextPageToken"] = page["nextPageToken"]
        return [ticket for key in keys if (ticket := self.issue(key))]

    def mark_started(self, key: str) -> None:
        """Move the issue to the first status of category "In Progress" its workflow offers. One that left "To Do" stays."""
        found = self.get("issue", key, fields="status", expand="transitions")
        if not found:
            raise RuntimeError(f"Jira has no {key}")
        if state_type(found["fields"]) != "unstarted":
            return
        to = next((move["id"] for move in found.get("transitions") or [] if state_type({"status": move["to"]}) == "started"), None)
        if not to:
            raise RuntimeError(f"it offers no move from {found['fields']['status']['name']} to a status of the category In Progress")
        self.post({"transition": {"id": to}}, "issue", key, "transitions")

    def issue(self, key: str) -> dict | None:
        """One issue, whoever has it and whatever its state. None when there is none. A moved issue has its new key.

        The issue comes first and its changelog after it. The other way round, an edit made in between would give its
        text under the name of the editor before.
        """
        found = self.get("issue", key, fields=self.FIELDS)
        if not found:
            return None
        f = found["fields"]
        return {"id": found["key"], "title": f["summary"], "description": text(f.get("description")),
                "assignee": account(f.get("assignee")), "state_type": state_type(f), "archived": False,
                "team": f["project"]["key"], "description_history": self.history(found["key"], f),
                "blocked_by": [{"id": other["key"], "state_type": state_type(other.get("fields") or {})}
                               for link in f.get("issuelinks") or [] if (other := link.get("inwardIssue"))
                               and link["type"]["inward"].strip().lower() == "is blocked by"]}

    def history(self, key: str, fields: dict) -> list[dict]:
        """Who wrote the description, oldest first. Creating the issue is the first write.

        Jira gives the oldest entries first, so the last edit is only known at the end, and every page is read.
        """
        edits, start, last = [{"at": utc(fields["created"]), "editor": account(fields.get("creator")) or ""}], 0, False
        while not last:
            page = self.get("issue", key, "changelog", startAt=start, maxResults=100)
            if not page or not page["values"] and not page["isLast"]:
                raise RuntimeError(f"Jira gave no end of the changelog of {key}")
            edits += [{"at": utc(entry["created"]), "editor": account(entry.get("author")) or ""}
                      for entry in page["values"] if any(item.get("fieldId") == "description" for item in entry["items"])]
            start, last = start + len(page["values"]), page["isLast"]
        return edits


def account(user: dict | None) -> str | None:
    return (user or {}).get("accountId")


def state_type(fields: dict) -> str:
    """The state type the checks know. A category with none keeps Jira's own word, and is no state to pick up from."""
    category = ((fields.get("status") or {}).get("statusCategory") or {}).get("key", "")
    return STATE_TYPES.get(category, category)


def utc(at: str) -> str:
    """Jira gives times in the reader's own zone, and the offset can differ between two of them. The checks sort them as text."""
    return datetime.fromisoformat(at).astimezone(timezone.utc).isoformat(timespec="milliseconds")


# ---------------------------------------------------------------- the description

IN_LINE = {"text", "hardBreak", "mention", "emoji", "date", "status", "inlineCard", "inlineExtension", "mediaInline", "placeholder"}
LISTS = {"bulletList", "orderedList", "taskList", "decisionList"}


def text(tree) -> str:
    """The document tree of a description as markdown. Bold, italics and colours go; a kind it does not know becomes its
    plain text."""
    return _block(tree) if isinstance(tree, dict) else ""


def _kids(node: dict) -> list[dict]:
    return node.get("content") or []


def _attr(node: dict, name: str, default=""):
    return (node.get("attrs") or {}).get(name) or default


def _inside(node: dict, gap: str = "\n\n") -> str:
    if any(kid.get("type") in IN_LINE for kid in _kids(node)) or node.get("type") == "paragraph":
        return "".join(map(_in_line, _kids(node)))
    return gap.join(part for kid in _kids(node) if (part := _block(kid)))


def _block(node: dict) -> str:
    kind = node.get("type")
    if kind == "heading":
        return f"{'#' * _attr(node, 'level', 1)} {' '.join(_inside(node).split())}".rstrip()
    if kind == "codeBlock":
        code, fence = "".join(kid.get("text") or "" for kid in _kids(node)), "```"
        while fence in code:
            fence += "`"
        return f"{fence}{_attr(node, 'language')}\n{code}\n{fence}"
    if kind == "rule":
        return "---"
    if kind == "blockquote":
        return "\n".join(f"> {line}".rstrip() for line in _inside(node).split("\n"))
    if kind == "table":
        return _table(node)
    if kind in LISTS:
        return _list(node)
    if not _kids(node):
        return _in_line(node)
    title = _attr(node, "title")  # of an expand
    return (f"{title}\n\n" if title else "") + _inside(node)


def _list(node: dict) -> str:
    lines, number = [], (node.get("attrs") or {}).get("order", 1)
    for item in _kids(node):
        if item.get("type") in LISTS:  # a task list stands in its parent, and not in an item
            mark, body = "  ", _list(item)
        elif node["type"] == "orderedList":
            mark, body, number = f"{number}. ", _inside(item, "\n"), number + 1
        else:
            done = {"TODO": "[ ] ", "DONE": "[x] "}.get(_attr(item, "state"), "")
            mark, body = "- ", done + _inside(item, "\n")
        lines.append(mark + "\n".join((" " * len(mark) + line) if line else "" for line in body.split("\n")).lstrip())
    return "\n".join(lines)


def _table(node: dict) -> str:
    """The first row is the header. A table that has none gets an empty one, so that no row is read as it."""
    rows, header = [], False
    for n, row in enumerate(_kids(node)):
        cells = []
        for cell in _kids(row):
            cells += [" ".join(_inside(cell, "\n").split()).replace("|", "\\|"), *[""] * (_attr(cell, "colspan", 1) - 1)]
        rows.append(cells)
        header = header or n == 0 and bool(cells) and all(cell.get("type") == "tableHeader" for cell in _kids(row))
    if not rows:
        return ""
    width = max(map(len, rows))
    rows = rows if header else [[], *rows]
    lines = [f"| {' | '.join([*cells, *[''] * (width - len(cells))])} |" for cells in rows]
    return "\n".join([lines[0], f"|{' --- |' * width}", *lines[1:]])


def _in_line(node: dict) -> str:
    kind = node.get("type")
    if kind == "text":
        return _marked(node)
    if kind == "hardBreak":
        return "\n"
    if kind == "date":
        try:
            return datetime.fromtimestamp(int(_attr(node, "timestamp")) / 1000, timezone.utc).date().isoformat()
        except (ValueError, OverflowError, OSError):
            return str(_attr(node, "timestamp"))
    if _kids(node):
        return "".join(map(_in_line, _kids(node)))
    return str(next((said for name in ("text", "url", "shortName", "title", "alt") if (said := _attr(node, name))), ""))


def _marked(node: dict) -> str:
    """The words, with the marks that change what they say: code, a link, and struck out."""
    words, marks = node.get("text") or "", {m.get("type"): m for m in node.get("marks") or []}
    href = _attr(marks.get("link", {}), "href")
    by_itself = href.split("://")[-1] == words.split("://")[-1]  # Jira links an address, and `run.py:12`, unasked
    if "code" in marks:
        words = f"`{words}`"
    if href and not by_itself:
        words = f"[{words}]({href})"
    return f"~~{words}~~" if "strike" in marks else words
