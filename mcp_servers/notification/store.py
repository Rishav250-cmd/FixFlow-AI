"""SQLite storage shared by the notification tools and the local fake sender."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("FIXFLOW_NOTIFICATION_DB", ROOT / "data/local-notifications/inbox.sqlite3"))


@contextmanager
def database(write=False):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    try:
        db.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY, event_id TEXT NOT NULL, recipient_id TEXT NOT NULL,
                channel TEXT NOT NULL, kind TEXT NOT NULL, complaint_id TEXT NOT NULL,
                address TEXT NOT NULL, subject TEXT NOT NULL, message TEXT NOT NULL,
                status TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(event_id, recipient_id, channel)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS fake_mailbox (
                notification_id INTEGER PRIMARY KEY, address TEXT NOT NULL,
                subject TEXT NOT NULL, message TEXT NOT NULL
            )
        """)
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    finally:
        db.close()


def fake_send_email(db, notification_id, address, subject, message):
    """Capture the email in the same local transaction as its delivery record."""
    db.execute("INSERT INTO fake_mailbox VALUES (?, ?, ?, ?)",
               (notification_id, address, subject, message))
