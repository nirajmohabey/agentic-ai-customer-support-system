"""Authenticated, explicit ticket writes with bounded SQLite retention."""

from contextlib import closing
from pathlib import Path
import sqlite3
import time
import uuid


class TicketLimit(Exception):
    pass


class TicketConflict(Exception):
    pass


MAX_TICKETS = 1024


def _priority(text):
    if any(k in text for k in ("urgent", "critical", "legal", "charge", "fraud")):
        return "high"
    if any(k in text for k in ("delay", "slow", "wrong")):
        return "medium"
    return "normal"


def _category(text):
    if any(k in text for k in ("bill", "payment", "refund", "charge")):
        return "billing"
    if any(k in text for k in ("ship", "deliver", "track", "package")):
        return "shipping"
    if any(k in text for k in ("account", "password", "login")):
        return "account"
    return "general"


def submit(path: Path, owner: str, source: str, request_id: str, query: str) -> str:
    description = " ".join(query.split())
    if not description or len(description) > 1024:
        raise ValueError("Invalid ticket description")
    now = int(time.time())
    with closing(sqlite3.connect(path, timeout=0.25)) as db, db:
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        db.execute(f"PRAGMA max_page_count={32 * 1024 * 1024 // page_size}")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS tickets (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, source TEXT NOT NULL,
            request_id TEXT NOT NULL, description TEXT NOT NULL, created INTEGER NOT NULL,
            priority TEXT NOT NULL, category TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', UNIQUE(owner,request_id))""")
        cutoff = now - 30 * 86400
        previous = db.execute(
            "SELECT id,description FROM tickets WHERE owner=? AND request_id=? AND created>=?",
            (owner, request_id, cutoff),
        ).fetchone()
        if previous:
            if previous[1] != description:
                raise TicketConflict()
            return previous[0]
        duplicate = db.execute(
            "SELECT id FROM tickets WHERE owner=? AND description=? AND created>=?",
            (owner, description, now - 86400),
        ).fetchone()
        if duplicate:
            return duplicate[0]

        for column, value, burst, daily in (("owner", owner, 3, 20), ("source", source, 6, 60)):
            count, recent = db.execute(
                f"SELECT count(*),count(CASE WHEN created>=? THEN 1 END) FROM tickets WHERE {column}=? AND created>=?",
                (now - 60, value, now - 86400),
            ).fetchone()
            if count >= daily or recent >= burst:
                raise TicketLimit()
        if db.execute("SELECT count(*) FROM tickets WHERE created>=?", (cutoff,)).fetchone()[0] >= MAX_TICKETS:
            raise TicketLimit()
        db.execute("DELETE FROM tickets WHERE created<?", (cutoff,))
        ticket = "TKT-" + uuid.uuid4().hex.upper()
        db.execute(
            "INSERT INTO tickets(id,owner,source,request_id,description,created,priority,category) VALUES (?,?,?,?,?,?,?,?)",
            (ticket, owner, source, request_id, description, now, _priority(description.lower()), _category(description.lower())),
        )
        return ticket
