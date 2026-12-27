import json
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from mcp.server.fastmcp import FastMCP

from .calendar_store import ROOT, active_bookings, calendar, find_reservation


mcp = FastMCP("FixFlow Scheduling", port=8001)
CAMPUS_TIME = timezone(timedelta(hours=5, minutes=30))
HOLD_SECONDS = 15 * 60


def timestamp(value: str) -> int:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None or moment.second or moment.microsecond:
        raise ValueError("Use a whole-minute ISO timestamp with a timezone offset")
    return int(moment.timestamp())


def campus_time(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, CAMPUS_TIME).isoformat()


def on_shift(start: int, end: int) -> bool:
    # Synthetic daily shift for the demo: 09:00 to 17:00 campus time.
    local = datetime.fromtimestamp(start, CAMPUS_TIME)
    opening = local.replace(hour=9, minute=0, second=0)
    closing = opening + timedelta(hours=8)
    return opening.timestamp() <= start < end <= closing.timestamp()


def available(technician_id: str) -> bool:
    with (ROOT / "data/seed/technicians.json").open(encoding="utf-8") as file:
        for tech in json.load(file):
            if tech["technician_id"] == technician_id:
                return tech["availability"] == "available"
    raise ValueError(f"Unknown technician: {technician_id}")


def reservation(row) -> dict:
    result = {
        "reservation_id": row["id"], "complaint_id": row["complaint_id"],
        "technician_id": row["technician_id"], "status": row["status"],
        "start": campus_time(row["start"]), "end": campus_time(row["end"]),
    }
    if row["status"] == "held":
        result["expires_at"] = campus_time(row["expires"])
    return result


def active_for_complaint(db, complaint, now):
    return db.execute("""
        SELECT * FROM reservations WHERE complaint_id = ?
        AND (status = 'confirmed' OR (status = 'held' AND expires > ?))
    """, (complaint, now)).fetchone()


@mcp.tool()
def get_active_reservation(complaint_id: str) -> dict:
    """Recover a complaint's live hold or confirmed appointment when retrying scheduling."""
    with calendar() as db:
        row = active_for_complaint(db, complaint_id.strip().upper(), int(time.time()))
        return reservation(row) if row else {"status": "none"}


@mcp.tool()
def get_available_slots(technician_id: str, window_start: str, window_end: str,
                        duration_minutes: int) -> list[dict]:
    """Find non-overlapping options inside the student's window and the demo shift."""
    start, end = timestamp(window_start), timestamp(window_end)
    if not 0 < end - start <= 7 * 86400:
        raise ValueError("Supply a positive search window of up to seven days")
    if not 1 <= duration_minutes <= 480:
        raise ValueError("Duration must be between 1 and 480 minutes")
    tech = technician_id.strip().upper()
    if not available(tech):
        return []
    now = int(time.time())
    with calendar() as db:
        bookings = active_bookings(db, tech, now)

    slots = []
    cursor = max(start, (now // 60 + 1) * 60)
    duration = duration_minutes * 60
    while cursor + duration <= end:
        finish = cursor + duration
        if not on_shift(cursor, finish):
            cursor += 60
            continue
        conflict = next((b for b in bookings if b["start"] < finish and cursor < b["end"]), None)
        if conflict:
            cursor = conflict["end"]
            continue
        slots.append({"start": campus_time(cursor), "end": campus_time(finish)})
        cursor = finish
    return slots


@mcp.tool()
def reserve_appointment_slot(complaint_id: str, technician_id: str, start: str, end: str) -> dict:
    """Hold a future slot for 15 minutes. Retrying the same active hold returns its ID."""
    complaint = complaint_id.strip().upper()
    tech = technician_id.strip().upper()
    begin, finish = timestamp(start), timestamp(end)
    if not complaint or not on_shift(begin, finish):
        raise ValueError("Provide a complaint ID and a positive interval inside the shift")
    if not available(tech):
        raise ValueError("Technician is unavailable")
    with calendar(write=True) as db:
        now = int(time.time())
        if begin <= now:
            raise ValueError("The slot must start in the future")
        existing = active_for_complaint(db, complaint, now)
        if existing:
            if (existing["technician_id"], existing["start"], existing["end"]) == (tech, begin, finish):
                return reservation(existing)
            raise ValueError("Complaint already has an active reservation")
        for booking in active_bookings(db, tech, now):
            if booking["start"] < finish and begin < booking["end"]:
                raise ValueError("Slot overlaps an existing reservation")
        reservation_id = str(uuid4())
        db.execute("""
            INSERT INTO reservations (id, complaint_id, technician_id, start, end, expires, status)
            VALUES (?, ?, ?, ?, ?, ?, 'held')
        """, (reservation_id, complaint, tech, begin, finish, min(begin, now + HOLD_SECONDS)))
        return reservation(find_reservation(db, reservation_id))


def read_admin_approval(reservation_id: str) -> dict | None:
    """Integration point for Rishav's trusted approval store. No provider is connected yet."""
    return None


@mcp.tool()
def confirm_appointment(reservation_id: str) -> dict:
    """Confirm a live hold only when the trusted admin record approves its exact details."""
    with calendar(write=True) as db:
        row = find_reservation(db, reservation_id)
        if row["status"] == "confirmed":
            return reservation(row)
        if row["status"] != "held" or row["expires"] <= time.time():
            raise ValueError("A live hold is required")
        approval = read_admin_approval(reservation_id)
        details = reservation(row)
        fields = ("reservation_id", "complaint_id", "technician_id", "start", "end")
        if (not approval or approval.get("decision") != "approved" or not approval.get("approval_id")
                or any(approval.get(key) != details[key] for key in fields)):
            raise ValueError("Matching admin approval is required")
        if not available(row["technician_id"]) or row["expires"] <= time.time():
            raise ValueError("Technician unavailable or hold expired")
        db.execute("UPDATE reservations SET status = 'confirmed', approval_id = ? WHERE id = ?",
                   (approval["approval_id"], reservation_id))
        return reservation(find_reservation(db, reservation_id))


@mcp.tool()
def cancel_reservation(reservation_id: str) -> dict:
    """Release a pending hold. A confirmed appointment cannot be cancelled by this tool."""
    with calendar(write=True) as db:
        row = find_reservation(db, reservation_id)
        if row["status"] == "confirmed":
            raise ValueError("Cannot release a confirmed appointment")
        if row["status"] == "completed":
            raise ValueError("Cannot release a completed appointment")
        db.execute("UPDATE reservations SET status = 'cancelled' WHERE id = ?", (reservation_id,))
        return reservation(find_reservation(db, reservation_id))


@mcp.tool()
def complete_appointment(reservation_id: str) -> dict:
    """Mark a confirmed appointment as completed when the job is done. Repeating it is harmless."""
    with calendar(write=True) as db:
        row = find_reservation(db, reservation_id)
        if row["status"] not in ("confirmed", "completed"):
            raise ValueError("Only a confirmed appointment can be completed")
        db.execute("UPDATE reservations SET status = 'completed' WHERE id = ?", (reservation_id,))
        return reservation(find_reservation(db, reservation_id))


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
