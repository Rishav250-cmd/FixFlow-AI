import re
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from mcp_servers.complaint import store as campus

from .store import database, fake_send_email


mcp = FastMCP("FixFlow Notifications", port=8002)
Kind = Literal["status_update", "reminder", "escalation", "assignment_confirmed"]
LOCAL_PART = r"[A-Za-z0-9_+%'-]+(?:\.[A-Za-z0-9_+%'-]+)*"
DOMAIN_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
EMAIL = re.compile(rf"{LOCAL_PART}@{DOMAIN_LABEL}(?:\.{DOMAIN_LABEL})+")
MESSAGES = {
    "status_update": ("Status update", "There is a new status update for your complaint."),
    "reminder": ("Follow-up reminder", "Please review the progress of this complaint."),
    "escalation": ("Complaint escalated", "This complaint needs attention after a missed deadline."),
    "assignment_confirmed": ("Assignment confirmed", "The approved maintenance assignment is confirmed."),
}


def check_id(value: str) -> str:
    value = value.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value):
        raise ValueError("Use a nonempty ID containing letters, numbers, dots, colons, dashes or underscores")
    return value


def read_confirmed_assignment(event_id: str) -> dict | None:
    """Look up the approved job behind an event such as assigned-<reservation ID>, in PostgreSQL."""
    kind, _, reservation_id = event_id.partition("-")
    if kind != "assigned":
        return None
    with campus.database() as db:
        job = campus.find_assignment(db, reservation_id)
    return job and {**job, "event_id": event_id, "status": "confirmed"}


def require_approval(event_id, complaint_id, recipient_id, address):
    assignment = read_confirmed_assignment(event_id)
    if (not assignment or assignment.get("event_id") != event_id
            or assignment.get("complaint_id") != complaint_id
            or assignment.get("status") != "confirmed" or not assignment.get("approval_id")):
        raise ValueError("A matching approved and confirmed assignment is required")
    recipients = assignment.get("recipients", {})
    if recipient_id not in recipients or (address and recipients[recipient_id] != address):
        raise ValueError("Recipient does not match the approved assignment")


def deliver(channel, event_id, recipient_id, complaint_id, kind, address=""):
    event_id, recipient_id, complaint_id = map(check_id, (event_id, recipient_id, complaint_id))
    subject, message = MESSAGES[kind]
    subject = f"{complaint_id}: {subject}"
    with database(write=True) as db:
        row = db.execute("""
            SELECT * FROM notifications WHERE event_id = ? AND recipient_id = ? AND channel = ?
        """, (event_id, recipient_id, channel)).fetchone()
        if row:
            if (row["kind"], row["complaint_id"], row["address"]) != (kind, complaint_id, address):
                raise ValueError("This event already has a different delivery for that recipient and channel")
            if row["status"] != "failed":
                return {"notification_id": row["id"], "status": row["status"]}

        if kind == "assignment_confirmed":
            require_approval(event_id, complaint_id, recipient_id, address)
        if row:
            notification_id = row["id"]
        else:
            notification_id = db.execute("""
                INSERT INTO notifications
                    (event_id, recipient_id, channel, kind, complaint_id, address, subject, message, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'stored')
            """, (event_id, recipient_id, channel, kind, complaint_id, address, subject, message)).lastrowid

        status = "stored"
        if channel == "email":
            try:
                fake_send_email(db, notification_id, address, subject, message)
                status = "simulated"
            except OSError:
                status = "failed"
            db.execute("UPDATE notifications SET status = ? WHERE id = ?", (status, notification_id))
        return {"notification_id": notification_id, "status": status}


@mcp.tool()
def create_in_app_notification(event_id: str, recipient_id: str, complaint_id: str, kind: Kind) -> dict:
    """Store one templated inbox message per event and recipient."""
    return deliver("in_app", event_id, recipient_id, complaint_id, kind)


@mcp.tool()
def send_email_notification(event_id: str, recipient_id: str, complaint_id: str,
                            kind: Kind, email: str) -> dict:
    """Simulate email delivery locally. Retry a failed delivery with the same arguments."""
    email = email.strip()
    if len(email) > 254 or not EMAIL.fullmatch(email):
        raise ValueError("Supply one email address, such as student@example.test")
    return deliver("email", event_id, recipient_id, complaint_id, kind, email)


@mcp.tool()
def list_in_app_notifications(recipient_id: str) -> list[dict]:
    """Return one recipient's in-app inbox, newest first."""
    with database() as db:
        rows = db.execute("""
            SELECT id AS notification_id, event_id, recipient_id, complaint_id, kind,
                   subject, message, status, created_at
            FROM notifications WHERE channel = 'in_app' AND recipient_id = ?
            ORDER BY id DESC
        """, (check_id(recipient_id),))
        return [dict(row) for row in rows]


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    mcp.run(transport="streamable-http")
