"""SQLite storage for leads, emails, calls and opt-outs."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT, company TEXT, industry TEXT, city TEXT,
    country TEXT, phone TEXT, website TEXT, timezone TEXT, score INTEGER, reasons TEXT,
    status TEXT NOT NULL DEFAULT 'new'
);
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id), step INTEGER NOT NULL, subject TEXT,
    body TEXT, status TEXT NOT NULL DEFAULT 'draft', due TEXT NOT NULL, sent_at TEXT, UNIQUE (lead_id, step)
);
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id), outcome TEXT NOT NULL, notes TEXT, at TEXT
);
CREATE TABLE IF NOT EXISTS opt_outs (contact TEXT PRIMARY KEY, reason TEXT, at TEXT);
"""


def now() -> datetime:
    return datetime.now(UTC)


def digits(phone: str | None) -> str:
    return "".join(c for c in phone or "" if c.isdigit())


class Store:
    def __init__(self, path: str | Path = "outreach.db"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)

    def rows(self, sql: str, *values) -> list[dict]:
        return [dict(row) for row in self.db.execute(sql, values)]

    def run(self, sql: str, *values) -> int:
        with self.db:
            return self.db.execute(sql, values).rowcount

    def lead(self, lead_id: int) -> dict:
        found = self.rows("SELECT * FROM leads WHERE id = ?", lead_id)
        if not found:
            raise LookupError(f"lead {lead_id} not found")
        return found[0]

    def opted_out(self, lead: dict) -> bool:
        contacts = [lead["email"].lower(), digits(lead.get("phone")) or "-"]
        return bool(self.rows("SELECT 1 FROM opt_outs WHERE contact IN (?, ?)", *contacts))

    def opt_out(self, lead_id: int, reason: str) -> None:
        """Block the email address and phone number for good, and cancel anything still waiting."""
        lead = self.lead(lead_id)
        with self.db:
            for contact in filter(None, (lead["email"].lower(), digits(lead["phone"]))):
                self.db.execute("INSERT OR IGNORE INTO opt_outs VALUES (?, ?, ?)", (contact, reason, now().isoformat()))
            self.db.execute("UPDATE leads SET status = 'opted_out' WHERE id = ?", (lead_id,))
            self._cancel(lead_id)

    def stop_emails(self, lead_id: int, status: str) -> None:
        with self.db:
            self.db.execute("UPDATE leads SET status = ? WHERE id = ?", (status, lead_id))
            self._cancel(lead_id)

    def _cancel(self, lead_id: int) -> None:
        self.db.execute(
            "UPDATE emails SET status = 'cancelled' WHERE lead_id = ? AND status IN ('draft', 'approved', 'failed')",
            (lead_id,),
        )
