"""Local SQLite storage for the standalone Scheduling MCP server."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.getenv("FIXFLOW_SCHEDULING_DB", ROOT / "data/local-scheduling/calendar.sqlite3"))


@contextmanager
def calendar(write=False):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    try:
        db.execute("""
            CREATE TABLE IF NOT EXISTS reservations (
                id TEXT PRIMARY KEY, complaint_id TEXT NOT NULL, technician_id TEXT NOT NULL,
                start INTEGER NOT NULL, end INTEGER NOT NULL, expires INTEGER NOT NULL,
                status TEXT NOT NULL, approval_id TEXT
            )
        """)
        if write:
            # Acquire the write lock before checking for conflicts.
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    finally:
        db.close()


def active_bookings(db, technician_id, now):
    return db.execute("""
        SELECT * FROM reservations WHERE technician_id = ?
        AND (status = 'confirmed' OR (status = 'held' AND expires > ?))
        ORDER BY start
    """, (technician_id, now)).fetchall()


def find_reservation(db, reservation_id):
    row = db.execute("SELECT * FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown reservation ID")
    return row
