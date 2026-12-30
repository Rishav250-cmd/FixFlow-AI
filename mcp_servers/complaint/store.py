"""PostgreSQL access for the Complaint MCP server. The tables are in docs/database.sql."""

import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import UUID

import psycopg
from psycopg.rows import dict_row


CAMPUS_TIME = timezone(timedelta(hours=5, minutes=30))
FIELDS = """complaint_id, student_id, building_id, room_number, description, window_start, window_end,
    category, severity, summary, is_emergency, department_id, priority, duplicate_of,
    status, resolution, resolution_note, resolved_at, assigned_technician_id,
    cycle_id, workflow_stage, due_at, created_at, updated_at"""
# What backend/agents/follow_up.py needs to check one complaint.
FOLLOW_UP_FIELDS = """complaint_id, status, cycle_id, due_at, remind_at, reminder_recipient_id,
    escalation_recipient_id, follow_up_events, follow_up_claim_id, follow_up_claimed_until, duplicate_of"""


class ServiceUnavailable(Exception):
    """The database or the embedding model could not be reached. Trying again may work."""

    def __init__(self, service):
        # Clients look for this wording to decide whether to retry.
        super().__init__(f"Service unavailable: {service}")


@contextmanager
def database():
    """One transaction: saved if the block succeeds, undone if it raises an error."""
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("Set DATABASE_URL in the project-root .env file")
    try:
        with psycopg.connect(url, row_factory=dict_row, connect_timeout=5) as db:
            yield db
    except psycopg.OperationalError as error:
        # The original message can contain the host and user name, so it is not passed on.
        raise ServiceUnavailable("database") from error


def find_complaint(db, complaint_id, lock=False, fields=FIELDS):
    row = db.execute(f"SELECT {fields} FROM complaints WHERE complaint_id = %s" + (" FOR UPDATE" if lock else ""),
                     (complaint_id,)).fetchone()
    if row is None:
        raise ValueError(f"No complaint found with ID {complaint_id}")
    return row


def find_assignment(db, reservation_id):
    """The job made from a confirmed booking, and the people to tell. None if there is no such job."""
    row = db.execute("""
        SELECT j.assignment_id, r.reservation_id, r.complaint_id, r.approval_id, a.decided_by,
               student.user_id AS student_id, student.email AS student_email,
               technician.user_id AS technician_id, technician.email AS technician_email
        FROM assignments j
        JOIN reservations r ON r.reservation_id = j.reservation_id AND r.status IN ('confirmed', 'completed')
        JOIN approvals a ON a.approval_id = r.approval_id
        JOIN complaints c ON c.complaint_id = r.complaint_id
        JOIN users technician ON technician.user_id = r.technician_id
        LEFT JOIN users student ON student.user_id = c.student_id
        WHERE r.reservation_id::text = %s
    """, (reservation_id,)).fetchone()
    if row is None:
        return None
    recipients = {row[f"{person}_id"]: row[f"{person}_email"] for person in ("student", "technician")
                  if row[f"{person}_id"]}  # old seed complaints have no student
    return {**as_json({key: row[key] for key in ("assignment_id", "reservation_id", "complaint_id", "approval_id",
                                                 "decided_by")}), "recipients": recipients}


def as_json(row):
    """Give times in campus time with an offset, as docs/api-contract.md requires."""
    def convert(value):
        if isinstance(value, datetime):
            return value.astimezone(CAMPUS_TIME).isoformat()
        return str(value) if isinstance(value, UUID) else value

    return {key: convert(value) for key, value in row.items()}
