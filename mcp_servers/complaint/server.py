"""Complaint MCP server: register complaints and save what the agents find out about them."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from psycopg.types.json import Jsonb
from typing_extensions import TypedDict

from data.seed.room_rules import is_valid_room

from .embedding import embed
from .store import FOLLOW_UP_FIELDS, as_json, database, find_complaint


mcp = FastMCP("FixFlow Complaints", port=8003)
Category = Literal["Electrical", "Plumbing", "Civil", "Housekeeping", "Network and IT", "Other"]
Level = Literal["low", "medium", "high"]
CLAIM_TIME = timedelta(seconds=60)  # the follow-up worker spends at most 30 seconds on a complaint


class FollowUpEvent(TypedDict):
    """One reminder or escalation that was sent, as made by backend/agents/follow_up.py."""

    event_id: str
    kind: Literal["reminder", "escalation"]
    cycle_id: str
    recipient_id: str
    checked_at: str
    notification_id: int


def clean_id(value: str) -> str:
    return value.strip().upper()


def required_text(value: str, name: str, longest: int) -> str:
    value = value.strip()
    if not 1 <= len(value) <= longest:
        raise ValueError(f"{name} must have 1 to {longest} characters")
    return value


def read_time(value: str, name: str) -> datetime:
    try:
        time = datetime.fromisoformat(value.strip())
    except ValueError:
        time = None
    if time is None or time.utcoffset() is None:
        raise ValueError(f"{name} must be a time with an offset, such as 2026-12-28T16:00+05:30")
    return time


def read_window(window_start: str, window_end: str):
    if not window_start and not window_end:
        return None, None
    if not window_start or not window_end:
        raise ValueError("Give both window_start and window_end, or neither")
    start, end = read_time(window_start, "window_start"), read_time(window_end, "window_end")
    if any(time.second or time.microsecond for time in (start, end)):
        raise ValueError("window_start and window_end must be whole minutes")
    if start <= datetime.now(timezone.utc) or not timedelta(0) < end - start <= timedelta(days=7):
        raise ValueError("The window must be in the future and at most 7 days long")
    return start, end


def require_registered(complaint):
    if complaint["status"] != "registered":
        raise ValueError(f"{complaint['complaint_id']} is {complaint['status']}, not registered")


def require_not_claimed(db, complaint_id):
    """Stop if the follow-up worker is checking this complaint. Lock the complaint first."""
    if db.execute("SELECT 1 FROM complaints WHERE complaint_id = %s AND follow_up_claimed_until > now()",
                  (complaint_id,)).fetchone():
        raise ValueError(f"Busy: the follow-up worker is checking {complaint_id}. Try again in a few seconds.")


@mcp.tool()
def create_complaint(student_id: str, building_id: str, description: str, room_number: str = "",
                     window_start: str = "", window_end: str = "") -> dict:
    """Register a new complaint. The caller must take student_id from the student's login."""
    student, building = clean_id(student_id), clean_id(building_id)
    room = clean_id(room_number) or None
    description = required_text(description, "The description", 2000)
    start, end = read_window(window_start, window_end)
    with database() as db:
        if not db.execute("SELECT 1 FROM users WHERE user_id = %s AND role = 'student' AND is_active",
                          (student,)).fetchone():
            raise ValueError(f"No active student found with ID {student}")
        place = db.execute("SELECT building_id, rooms, floors, room_style FROM buildings "
                           "WHERE building_id = %s", (building,)).fetchone()
        if place is None:
            raise ValueError(f"No building found with ID {building}")
        # Only hostels have room rules. Other buildings accept any text.
        if room and place["room_style"] and not is_valid_room(place, room):
            raise ValueError(f"{building} has no room {room}")
        row = db.execute("""
            INSERT INTO complaints (student_id, building_id, room_number, description,
                                    window_start, window_end, workflow_stage)
            VALUES (%s, %s, %s, %s, %s, %s, 'analysing') RETURNING complaint_id
        """, (student, building, room, description, start, end)).fetchone()
        return as_json(find_complaint(db, row["complaint_id"]))


@mcp.tool()
def get_complaint(complaint_id: str) -> dict:
    """Look up one complaint by its ID, such as CF-1201."""
    with database() as db:
        return as_json(find_complaint(db, clean_id(complaint_id)))


@mcp.tool()
def save_analysis(complaint_id: str, category: Category, severity: Level, summary: str,
                  is_emergency: bool) -> dict:
    """Save what the Complaint Analysis agent found, and prepare the complaint for duplicate search."""
    complaint_id = clean_id(complaint_id)
    summary = required_text(summary, "The summary", 200)
    with database() as db:
        require_registered(find_complaint(db, complaint_id))
    # The embedding is made first, outside a transaction. If it fails, nothing is half saved.
    vector = str(embed(summary))
    with database() as db:
        require_registered(find_complaint(db, complaint_id, lock=True))
        db.execute("""
            UPDATE complaints SET category = %s, severity = %s, summary = %s, is_emergency = %s,
                                  embedding = %s::vector, updated_at = now()
            WHERE complaint_id = %s
        """, (category, severity, summary, is_emergency, vector, complaint_id))
    return {"complaint_id": complaint_id, "category": category, "severity": severity,
            "summary": summary, "is_emergency": is_emergency}


@mcp.tool()
def find_similar_complaints(complaint_id: str) -> dict:
    """Find 5 similar open complaints in the same building and category, those from the same room first."""
    with database() as db:
        new = find_complaint(db, clean_id(complaint_id))
        if new["category"] is None:
            raise ValueError("Save the analysis before searching for similar complaints")
        similar = db.execute("""
            SELECT old.complaint_id, old.status, old.description, old.room_number,
                   round((1 - (old.embedding <=> new.embedding))::numeric, 3)::float AS similarity
            FROM complaints new
            JOIN complaints old ON old.building_id = new.building_id AND old.category = new.category
                               AND old.complaint_id <> new.complaint_id
            WHERE new.complaint_id = %s AND old.status <> 'resolved' AND old.duplicate_of IS NULL
            ORDER BY coalesce(old.room_number = new.room_number, false) DESC,
                     old.embedding <=> new.embedding, old.complaint_id
            LIMIT 5
        """, (new["complaint_id"],)).fetchall()
        # Counts this complaint too. Linked duplicates are the same problem, so they are left out.
        recurring = db.execute("""
            SELECT count(*) AS total FROM complaints
            WHERE building_id = %s AND category = %s AND created_at <= %s
              AND created_at > %s - interval '30 days'
              AND (duplicate_of IS NULL OR complaint_id = %s)
        """, (new["building_id"], new["category"], new["created_at"], new["created_at"],
              new["complaint_id"])).fetchone()
    return {"similar_complaints": similar, "recurring_count": recurring["total"]}


@mcp.tool()
def save_routing(complaint_id: str, department_id: str, priority: Level) -> dict:
    """Save the department and priority chosen by the Routing agent."""
    complaint_id, department = clean_id(complaint_id), clean_id(department_id)
    with database() as db:
        require_registered(find_complaint(db, complaint_id, lock=True))
        if not db.execute("SELECT 1 FROM departments WHERE department_id = %s", (department,)).fetchone():
            raise ValueError(f"No department found with ID {department}")
        db.execute("UPDATE complaints SET department_id = %s, priority = %s, updated_at = now() "
                   "WHERE complaint_id = %s", (department, priority, complaint_id))
    return {"complaint_id": complaint_id, "department_id": department, "priority": priority}


@mcp.tool()
def link_duplicate(complaint_id: str, duplicate_of: str) -> dict:
    """Link a new complaint to an open one about the same problem. Repeating it is harmless."""
    complaint_id, original_id = clean_id(complaint_id), clean_id(duplicate_of)
    if complaint_id == original_id:
        raise ValueError("A complaint cannot be a duplicate of itself")
    with database() as db:
        # Always lock in the same order, so two requests can never block each other.
        rows = {key: find_complaint(db, key, lock=True) for key in sorted((complaint_id, original_id))}
        new, original = rows[complaint_id], rows[original_id]
        result = {"complaint_id": complaint_id, "duplicate_of": original_id}
        if new["duplicate_of"] == original_id:
            return result
        require_registered(new)
        if new["duplicate_of"]:
            raise ValueError(f"{complaint_id} is already linked to {new['duplicate_of']}")
        if original["status"] == "resolved" or original["duplicate_of"]:
            raise ValueError(f"{original_id} must be open and not a duplicate itself")
        if new["category"] is None or any(new[key] != original[key] for key in ("building_id", "category")):
            raise ValueError("Duplicates must have the same building and category")
        if db.execute("SELECT 1 FROM complaints WHERE duplicate_of = %s", (complaint_id,)).fetchone():
            raise ValueError(f"Other complaints are linked to {complaint_id}")
        require_not_claimed(db, complaint_id)
        db.execute("UPDATE complaints SET duplicate_of = %s, updated_at = now() WHERE complaint_id = %s",
                   (original_id, complaint_id))
    return result


@mcp.tool()
def close_complaint(complaint_id: str, reason: str) -> dict:
    """Reject a complaint after an admin decided to. Linked duplicates get the same result."""
    complaint_id = clean_id(complaint_id)
    reason = required_text(reason, "The reason", 500)
    with database() as db:
        complaint = find_complaint(db, complaint_id, lock=True)
        if complaint["resolution"] != "rejected":  # repeating the call changes nothing
            require_registered(complaint)
            require_not_claimed(db, complaint_id)
            db.execute("""
                UPDATE complaints SET status = 'resolved', resolution = 'rejected', resolution_note = %s,
                                      resolved_at = now(), updated_at = now()
                WHERE complaint_id = %s OR (duplicate_of = %s AND status <> 'resolved')
            """, (reason, complaint_id, complaint_id))
            complaint = find_complaint(db, complaint_id)
        linked = db.execute("SELECT complaint_id FROM complaints WHERE duplicate_of = %s ORDER BY complaint_id",
                            (complaint_id,)).fetchall()
    complaint = as_json(complaint)
    return {**{key: complaint[key] for key in ("complaint_id", "status", "resolution", "resolution_note",
                                               "resolved_at")},
            "linked_complaints": [row["complaint_id"] for row in linked]}


@mcp.tool()
def set_follow_up_plan(complaint_id: str, cycle_id: str, due_at: str, remind_at: str,
                       reminder_recipient_id: str, escalation_recipient_id: str) -> dict:
    """Save when an assigned complaint is due, and who gets the reminder and the escalation."""
    complaint_id, cycle_id = clean_id(complaint_id), cycle_id.strip()
    plan = {"due_at": read_time(due_at, "due_at"), "remind_at": read_time(remind_at, "remind_at"),
            "reminder_recipient_id": clean_id(reminder_recipient_id),
            "escalation_recipient_id": clean_id(escalation_recipient_id)}
    if plan["remind_at"] >= plan["due_at"]:
        raise ValueError("remind_at must be before due_at")
    with database() as db:
        complaint = find_complaint(db, complaint_id, lock=True, fields=FOLLOW_UP_FIELDS)
        if complaint["status"] not in ("assigned", "in_progress"):
            raise ValueError(f"{complaint_id} is {complaint['status']}. Only an assigned complaint gets a plan")
        if complaint["cycle_id"] != cycle_id:
            raise ValueError(f"{complaint_id} is in cycle {complaint['cycle_id']}, not {cycle_id}")
        for user in (plan["reminder_recipient_id"], plan["escalation_recipient_id"]):
            if not db.execute("SELECT 1 FROM users WHERE user_id = %s AND is_active", (user,)).fetchone():
                raise ValueError(f"No active user found with ID {user}")
        if any(complaint[key] != value for key, value in plan.items()):
            require_not_claimed(db, complaint_id)
            # A new recipient or deadline could send the same reminder to a second person.
            if any(event["cycle_id"] == cycle_id for event in complaint["follow_up_events"].values()):
                raise ValueError(f"A follow-up was already sent for {complaint_id}, so its plan cannot change")
            db.execute("""
                UPDATE complaints SET due_at = %s, remind_at = %s, reminder_recipient_id = %s,
                                      escalation_recipient_id = %s, updated_at = now()
                WHERE complaint_id = %s
            """, (*plan.values(), complaint_id))
    return as_json({"complaint_id": complaint_id, "cycle_id": cycle_id, **plan})


@mcp.tool()
def claim_follow_up(complaint_id: str) -> dict:
    """Reserve a complaint for one follow-up check. Its status cannot change for up to 60 seconds."""
    complaint_id = clean_id(complaint_id)
    with database() as db:
        case = find_complaint(db, complaint_id, lock=True, fields=FOLLOW_UP_FIELDS)
        if case["duplicate_of"]:
            raise ValueError(f"{complaint_id} is a duplicate. Follow up {case['duplicate_of']} instead")
        if case["due_at"] is None:
            raise ValueError(f"{complaint_id} has no follow-up plan yet")
        if case["status"] == "resolved":
            # It was finished after the worker listed it. There is nothing to protect.
            case.update(follow_up_claim_id=None, follow_up_claimed_until=None)
        else:
            require_not_claimed(db, complaint_id)
            case.update(db.execute("""
                UPDATE complaints SET follow_up_claim_id = %s, follow_up_claimed_until = now() + %s
                WHERE complaint_id = %s RETURNING follow_up_claim_id, follow_up_claimed_until
            """, (uuid4(), CLAIM_TIME, complaint_id)).fetchone())
    del case["duplicate_of"]
    return as_json(case)


@mcp.tool()
def save_follow_up(complaint_id: str, follow_up_claim_id: str,
                   follow_up_events: dict[str, FollowUpEvent]) -> dict:
    """Record what was sent and end the claim. Send an empty object if nothing was sent."""
    complaint_id, claim_id = clean_id(complaint_id), follow_up_claim_id.strip().lower()
    with database() as db:
        case = find_complaint(db, complaint_id, lock=True, fields=FOLLOW_UP_FIELDS)
        saved = case["follow_up_events"]
        for key, event in follow_up_events.items():
            if event["event_id"] != key:
                raise ValueError(f"Event {key} has a different event_id")
            if key in saved and saved[key] != event:
                raise ValueError(f"Event {key} is already saved and cannot change")
            if key not in saved and event["cycle_id"] != case["cycle_id"]:
                raise ValueError(f"Event {key} is not from cycle {case['cycle_id']}")
        if str(case["follow_up_claim_id"]) == claim_id:
            # Works after the 60 seconds too, unless another check has started: the message was sent.
            # New events are added to the old ones, so the history is never lost.
            saved = db.execute("""
                UPDATE complaints SET follow_up_events = follow_up_events || %s, follow_up_claim_id = NULL,
                                      follow_up_claimed_until = NULL, updated_at = now()
                WHERE complaint_id = %s RETURNING follow_up_events
            """, (Jsonb(follow_up_events), complaint_id)).fetchone()["follow_up_events"]
        elif not follow_up_events or any(key not in saved for key in follow_up_events):
            raise ValueError(f"This claim on {complaint_id} has ended. Claim it again")
        # Otherwise this is a repeat of a call that already worked.
    return {"complaint_id": complaint_id, "follow_up_events": saved}


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    mcp.run(transport="streamable-http")
