"""Collect open Filo issues, pull requests and review feedback using read-only requests."""

import json
import os
from urllib.request import Request, urlopen


REPOSITORY = "downloads-organizer-team/Filo"
API_ROOT = f"https://api.github.com/repos/{REPOSITORY}"


def get(path):
    headers = {"User-Agent": "filo-maintainer", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request(API_ROOT + path, headers=headers), timeout=25) as response:
        return json.load(response)


def pages(path, read):
    separator = "&" if "?" in path else "?"
    page = 1
    while True:
        rows = read(f"{path}{separator}per_page=100&page={page}")
        if not isinstance(rows, list):
            raise ValueError("GitHub did not return a list")
        yield from rows
        if len(rows) < 100:
            return
        page += 1


def feedback(row, channel):
    return {
        "id": f"{channel}/{row['id']}",
        "author": (row.get("user") or {}).get("login") or "",
        "body": row.get("body") or "",
        "state": row.get("state") or "",
        "commit": row.get("commit_id") or "",
    }


def collect(read=get):
    items = []
    for issue in pages("/issues?state=open", read):
        number = int(issue["number"])
        item = {
            "kind": "pr" if "pull_request" in issue else "issue",
            "number": number,
            "title": issue["title"],
            "body": issue.get("body") or "",
            "labels": [label["name"] for label in issue.get("labels", [])],
            "feedback": [],
        }
        if issue["comments"]:
            comments = pages(f"/issues/{number}/comments", read)
            item["feedback"].extend(feedback(row, "comment") for row in comments)
        if item["kind"] == "pr":
            pull = read(f"/pulls/{number}")
            if pull["state"] != "open":
                continue
            item.update(head=pull["head"]["sha"], base=pull["base"]["sha"], draft=pull["draft"])
            for endpoint, channel in (("reviews", "review"), ("comments", "inline")):
                rows = pages(f"/pulls/{number}/{endpoint}", read)
                item["feedback"].extend(feedback(row, channel) for row in rows)
        items.append(item)
    return {"repository": REPOSITORY, "complete": True, "items": items}
