"""Persistent synthetic complaint source for demonstrating the follow-up worker."""

import asyncio
import json
import os
import sqlite3
from contextlib import asynccontextmanager, closing
from datetime import datetime, timedelta, timezone
from pathlib import Path


DEFAULT_DB = Path(__file__).resolve().parents[1] / "data/local-follow-up/cases.sqlite3"


class DemoCases:
    def __init__(self, path=None, *, now=None):
        self.path = Path(path or os.getenv("FIXFLOW_FOLLOW_UP_DB", DEFAULT_DB))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        now = now or datetime.now(timezone.utc)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, record TEXT NOT NULL)")
            # Preserve deadlines and receipts when another worker starts or restarts.
            for complaint_id, status, due in [
                ("CF-WORKER-1", "assigned", now + timedelta(minutes=5)),
                ("CF-WORKER-2", "in_progress", now - timedelta(minutes=1)),
                ("CF-WORKER-3", "resolved", now - timedelta(minutes=1)),
            ]:
                case = dict(complaint_id=complaint_id, cycle_id="demo-1", status=status,
                            due_at=due.isoformat(), remind_at=(due - timedelta(minutes=10)).isoformat(),
                            reminder_recipient_id="WORKER-TECH", escalation_recipient_id="WORKER-ADMIN",
                            follow_up_events={})
                db.execute("INSERT OR IGNORE INTO cases VALUES (?, ?)", (complaint_id, json.dumps(case)))

    async def candidate_ids(self):
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute("""SELECT id FROM cases
                                 WHERE json_extract(record, '$.status') NOT IN ('resolved', 'closed')
                                 ORDER BY id""")
            return [row[0] for row in rows]

    @asynccontextmanager
    async def open_case(self, complaint_id):
        # SQLite serializes demo writers across processes. Yield the event loop
        # while waiting so another local task can finish its notification call.
        with closing(sqlite3.connect(self.path, timeout=0)) as db:
            while True:
                try:
                    db.execute("BEGIN IMMEDIATE")
                    break
                except sqlite3.OperationalError as error:
                    if error.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                        raise
                    await asyncio.sleep(0.05)
            row = db.execute("SELECT record FROM cases WHERE id = ?", (complaint_id,)).fetchone()
            case = json.loads(row[0]) if row else None
            yield case
            if case is not None:
                record = json.dumps(case)
                if record != row[0]:
                    db.execute("UPDATE cases SET record = ? WHERE id = ?", (record, complaint_id))
            db.commit()
