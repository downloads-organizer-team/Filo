"""Track Filo maintenance handoffs outside the source checkout. Python standard library."""

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import time
import uuid
from contextlib import closing
from pathlib import Path

from github_inbox import REPOSITORY, collect


LEASE_SECONDS = 90 * 60
TRANSITIONS = {
    "new": {"planned", "reviewing", "waiting", "finished"},
    "planned": {"built", "reviewing", "waiting"},
    "built": {"verified", "planned", "waiting"},
    "reviewing": {"verified", "planned", "waiting"},
    "verified": {"finished", "awaiting_merge", "planned", "waiting"},
}
MARKER = re.compile(r"^<!-- filo-maintainer:(?:issue|pr)-[1-9]\d*-v[1-9]\d* -->")


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS scans (id INTEGER PRIMARY KEY, started INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS items (
            number INTEGER PRIMARY KEY, version INTEGER NOT NULL, digest TEXT NOT NULL,
            payload TEXT NOT NULL, active INTEGER NOT NULL, stage TEXT NOT NULL,
            owner TEXT, expires REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY, number INTEGER NOT NULL, version INTEGER NOT NULL,
            stage TEXT NOT NULL, note TEXT NOT NULL
        );
    """)
    return db


def normalize(item, actor):
    number, kind = item["number"], item["kind"]
    if type(number) is not int or number < 1 or kind not in ("issue", "pr"):
        raise ValueError("Invalid GitHub item identity")
    if not all(isinstance(item[key], str) for key in ("title", "body")):
        raise ValueError("Expected a title and body")
    result = {key: item[key] for key in ("number", "kind", "title", "body")}
    result["labels"] = sorted(set(item["labels"]))
    if kind == "pr":
        for key in ("base", "head"):
            if not re.fullmatch("[a-f0-9]{40}", item[key]):
                raise ValueError(f"Missing verified {key} SHA for PR #{number}")
            result[key] = item[key]
        if type(item["draft"]) is not bool:
            raise ValueError("Expected a draft flag")
        result["draft"] = item["draft"]
    messages = {}
    for row in item["feedback"]:
        entry = {key: row[key] for key in ("id", "author", "body", "state", "commit")}
        if actor and entry["author"].casefold() == actor.casefold() and MARKER.match(entry["body"]):
            continue
        if entry["id"] in messages:
            raise ValueError(f"Duplicate feedback id on #{number}")
        messages[entry["id"]] = entry
    result["feedback"] = [messages[key] for key in sorted(messages)]
    return result


def sync(db, snapshot, started, actor=""):
    if snapshot["repository"] != REPOSITORY or snapshot["complete"] is not True:
        raise ValueError("Expected a complete open-item snapshot for Filo")
    incoming = [normalize(raw, actor) for raw in snapshot["items"]]
    numbers = {item["number"] for item in incoming}
    if len(numbers) != len(incoming):
        raise ValueError("Duplicate item in snapshot. Retry collection")
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT started FROM scans WHERE id = 1").fetchone()
        if previous and started <= previous["started"]:
            raise ValueError("A newer scan has already been applied")
        old = {row["number"]: row for row in db.execute("SELECT * FROM items")}
        for item in incoming:
            number = item["number"]
            payload = encode(item)
            digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            row = old.get(number)
            if row and row["digest"] == digest and row["active"]:
                continue
            version = row["version"] + 1 if row else 1
            db.execute("""INSERT OR REPLACE INTO items
                          (number, version, digest, payload, active, stage) VALUES (?, ?, ?, ?, 1, 'new')""",
                       (number, version, digest, payload))
        db.executemany("UPDATE items SET active=0, owner=NULL, expires=0 WHERE number=?",
                       ((number,) for number in old.keys() - numbers))
        db.execute("INSERT OR REPLACE INTO scans VALUES (1, ?)", (started,))


def pending(db):
    rows = db.execute("""SELECT * FROM items WHERE active=1 AND stage NOT IN ('finished','waiting','awaiting_merge')
                         AND expires<=? ORDER BY number""", (time.time(),))
    ready = []
    for row in rows:
        item = json.loads(row["payload"])
        ready.append({"number": row["number"], "version": row["version"], "stage": row["stage"],
                      "kind": item["kind"], "title": item["title"]})
    return ready


def merge_candidates(db):
    result = []
    for row in db.execute("SELECT payload FROM items WHERE active=1 AND stage='awaiting_merge' ORDER BY number"):
        item = json.loads(row["payload"])
        result.append({key: item[key] for key in ("number", "base", "head")})
    return result


def claim(db, number, version, resume=False):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM items WHERE number=? AND version=? AND active=1",
                         (number, version)).fetchone()
        now = time.time()
        if not row or row["expires"] > now or row["stage"] in ("finished", "awaiting_merge"):
            raise ValueError("Item changed, is closed, is finished, or already has a worker")
        stage = row["stage"]
        if stage == "waiting":
            if not resume:
                raise ValueError("Supply --resume only when new input resolves the wait")
            stage = "new"
        owner = uuid.uuid4().hex
        db.execute("UPDATE items SET owner=?, expires=?, stage=? WHERE number=?",
                   (owner, now + LEASE_SECONDS, stage, number))
        notes = db.execute("SELECT version,stage,note FROM notes WHERE number=? ORDER BY id",
                           (number,)).fetchall()
        return {"owner": owner, "version": version, "stage": stage,
                "item": json.loads(row["payload"]), "history": [dict(note) for note in notes]}


def record(db, number, version, owner, target, note):
    if not note.strip():
        raise ValueError("Record evidence or a handoff")
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT stage,payload FROM items WHERE number=? AND version=? AND owner=?
                            AND active=1 AND expires>?""", (number, version, owner, time.time())).fetchone()
        if not row:
            raise ValueError("Claim expired or item changed. Rescan before continuing")
        stage = row["stage"]
        if target not in {"release", "renew"} | TRANSITIONS.get(stage, set()):
            raise ValueError(f"Invalid transition from {stage} to {target}")
        if target == "awaiting_merge" and json.loads(row["payload"])["kind"] != "pr":
            raise ValueError("Only an independently verified PR can enter merge checks")
        next_stage = stage if target in ("release", "renew") else target
        free = target in ("finished", "waiting", "awaiting_merge", "release")
        db.execute("UPDATE items SET stage=?,owner=?,expires=? WHERE number=?",
                   (next_stage, None if free else owner, 0 if free else time.time() + LEASE_SECONDS, number))
        db.execute("INSERT INTO notes (number,version,stage,note) VALUES (?,?,?,?)",
                   (number, version, target, note.strip()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path, help="Persistent SQLite file outside all PR worktrees")
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("sync", help="Read all open items and print work ready to claim")
    scan.add_argument("--snapshot", type=Path, help="Use a complete UTF-8 connector snapshot instead of REST")
    scan.add_argument("--actor", default="", help="Verified GitHub login used for the agent's own comments")
    commands.add_parser("pending")
    commands.add_parser("merge-candidates", help="Reviewed PRs waiting for CI or a team member")
    take = commands.add_parser("claim")
    change = commands.add_parser("record")
    for command in (take, change):
        command.add_argument("number", type=int)
        command.add_argument("version", type=int)
    take.add_argument("--resume", action="store_true")
    change.add_argument("owner")
    destinations = set().union(*TRANSITIONS.values(), {"release", "renew"})
    change.add_argument("stage", choices=sorted(destinations))
    change.add_argument("--note-file", required=True, type=Path)
    args = parser.parse_args()
    with closing(connect(args.db)) as db:
        if args.command == "sync":
            started = time.time_ns()
            snapshot = json.loads(args.snapshot.read_text(encoding="utf-8-sig")) if args.snapshot else collect()
            sync(db, snapshot, started, args.actor)
        if args.command in ("sync", "pending"):
            result = pending(db)
        elif args.command == "merge-candidates":
            result = merge_candidates(db)
        elif args.command == "claim":
            result = claim(db, args.number, args.version, args.resume)
        else:
            record(db, args.number, args.version, args.owner, args.stage, args.note_file.read_text(encoding="utf-8-sig"))
            result = {"recorded": args.stage}
        print(encode(result))


if __name__ == "__main__":
    try:
        main()
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError) as error:
        sys.exit(f"Filo inbox: {error}")
