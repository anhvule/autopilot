"""A stand-in for Jira Cloud's REST API v3, in the shapes Atlassian documents. It answers `urlopen`, so no request leaves.

A field the client does not ask for is not in the answer, and a changelog comes oldest first, 100 entries to a page.
"""
import base64
import io
import json
import re
import urllib.error
from urllib.parse import parse_qs, urlsplit

SITE, EMAIL, TOKEN = "acme.atlassian.net", "owner@example.com", "jira-secret-token"
LOGIN = "Basic " + base64.b64encode(f"{EMAIL}:{TOKEN}".encode()).decode()
CATEGORIES = {"new": "To Do", "indeterminate": "In Progress", "done": "Done", "undefined": "No Category"}


def user(name):
    return name and {"accountId": name, "accountType": "atlassian", "active": True, "displayName": name.title()}


def status(category):
    return {"id": "1", "name": CATEGORIES[category], "statusCategory": {"id": 2, "key": category, "name": CATEGORIES[category]}}


def link(key, category="new", inward="is blocked by", end="inwardIssue"):
    """A link as the issue at its other end shows it: `inwardIssue` goes with the `inward` words."""
    return {"id": "10001", "type": {"id": "10000", "name": "Blocks", "inward": inward, "outward": "blocks"},
            end: {"id": "10004", "key": key, "fields": {"summary": "Other", "status": status(category)}}}


def change(at, who, field="description", **item):
    """One changelog entry. `who` None is a change with no author, as of a deleted account."""
    entry = {"id": "1", "created": at, "items": [
        {"field": field, "fieldtype": "jira", "fieldId": field, "from": None, "fromString": "a", "to": None, "toString": "b", **item}]}
    return {**entry, "author": user(who)} if who else entry


# the document tree of a description
def node(kind, *content, **attrs):
    return {"type": kind, **({"attrs": attrs} if attrs else {}), **({"content": list(content)} if content else {})}


def text(words, *marks):
    return {"type": "text", "text": words, **({"marks": [m if isinstance(m, dict) else {"type": m} for m in marks]} if marks else {})}


def para(*inline): return node("paragraph", *(text(i) if isinstance(i, str) else i for i in inline))
def heading(level, words): return node("heading", text(words), level=level)
def items(kind, *entries, **attrs): return node(kind, *(node("listItem", *e) for e in entries), **attrs)
def row(kind, *cells): return node("tableRow", *(node(kind, c if isinstance(c, dict) else para(c)) for c in cells))
def doc(*blocks): return {"type": "doc", "version": 1, "content": list(blocks)}


class FakeJira:
    PAGE = 100

    def __init__(self):
        self.issues, self.changes, self.asked = {}, {}, []
        self.fails = None    # what a request raises
        self.answers = None  # (code, body, headers) for every request instead of the real answer
        self.after_issue = None  # called when an issue was read, before its changelog is

    def add(self, key, *changes, **fields):
        self.issues[key] = {"summary": "Add a greeting", "description": None, "status": status("new"), "assignee": user("me"),
                            "creator": user("me"), "created": "2026-12-01T09:00:00.000+0000", "issuelinks": [],
                            "project": {"id": "10000", "key": key.split("-")[0], "name": "Example"}, **fields}
        self.changes[key] = list(changes)

    def urlopen(self, req, timeout=None):
        url = urlsplit(req.full_url)
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        self.asked.append((url.path, query))
        assert timeout, "a request with no timeout can hang a pass"
        assert (url.scheme, url.netloc, req.get_method()) == ("https", SITE, "GET"), req.full_url
        if self.fails:
            raise self.fails
        if self.answers:
            return self.answer(req, *self.answers)
        if req.get_header("Authorization") != LOGIN:
            return self.answer(req, 401, "Client must be authenticated to access this resource.")
        found = re.fullmatch(r"/rest/api/3/issue/([^/]+)(/changelog)?", url.path)
        key = found and found[1].upper()
        if key not in self.issues:
            return self.answer(req, 404, {"errorMessages": ["Issue does not exist or you do not have permission to see it."], "errors": {}})
        if found[2]:
            start, size = int(query.get("startAt", 0)), min(int(query.get("maxResults", self.PAGE)), self.PAGE)
            every = self.changes[key]
            return self.answer(req, 200, {"startAt": start, "maxResults": size, "total": len(every),
                                          "isLast": start + size >= len(every), "values": every[start:start + size]})
        fields = {name: value for name, value in self.issues[key].items() if name in query["fields"].split(",")}
        body = {"id": "10002", "key": key, "fields": json.loads(json.dumps(fields))}
        if self.after_issue:
            self.after_issue()
        return self.answer(req, 200, body)

    def answer(self, req, code, body, headers=None):
        raw = io.BytesIO((body if isinstance(body, str) else json.dumps(body)).encode())
        if code >= 400:
            raise urllib.error.HTTPError(req.full_url, code, "Refused", headers or {}, raw)
        return raw
