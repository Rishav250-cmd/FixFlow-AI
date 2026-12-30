"""Scheduling MCP server: find free slots, hold them and confirm them after an admin's approval."""

import time
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from mcp_servers.complaint.store import CAMPUS_TIME, database

from .calendar_store import (active_bookings, active_for_complaint, add_hold, end_old_holds, find_reservation,
                             latest_approval, lock_for_booking, set_status)


mcp = FastMCP("FixFlow Scheduling", port=8001)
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


def available(db, technician_id: str) -> bool:
    row = db.execute("SELECT availability FROM technicians WHERE technician_id = %s", (technician_id,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown technician: {technician_id}")
    return row["availability"] == "available"


def reservation(row) -> dict:
    result = {
        "reservation_id": row["id"], "complaint_id": row["complaint_id"],
        "technician_id": row["technician_id"], "status": row["status"],
        "start": campus_time(row["start"]), "end": campus_time(row["end"]),
    }
    if row["status"] == "held":
        result["expires_at"] = campus_time(row["expires"])
    return result


@mcp.tool()
def get_active_reservation(complaint_id: str) -> dict:
    """Recover a complaint's live hold or confirmed appointment when retrying scheduling."""
    with database() as db:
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
    now = int(time.time())
    with database() as db:
        if not available(db, tech):
            return []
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
    with database() as db:
        if not available(db, tech):
            raise ValueError("Technician is unavailable")
        lock_for_booking(db, complaint, tech)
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
        end_old_holds(db, complaint, tech, now)
        return reservation(add_hold(db, complaint, tech, begin, finish, min(begin, now + HOLD_SECONDS)))


def read_admin_approval(reservation_id: str) -> dict | None:
    """Read what the admin approved from the approvals table. Only the API writes there, never an agent.

    The approval is for a complaint, technician and time, because the hold may have been renewed
    since. If a newer proposal is still waiting, or was rejected, an older approval does not count.
    """
    with database() as db:
        row = latest_approval(db, reservation_id)
        if row is None or row["action"] not in ("approve", "edit"):
            return None
        booking = find_reservation(db, reservation_id)
    return {"approval_id": row["approval_id"], "decision": "approved", "reservation_id": booking["id"],
            "complaint_id": booking["complaint_id"], "technician_id": row["technician_id"],
            "start": campus_time(row["start"]), "end": campus_time(row["end"])}


@mcp.tool()
def confirm_appointment(reservation_id: str) -> dict:
    """Confirm a live hold only when the trusted admin record approves its exact details."""
    with database() as db:
        row = find_reservation(db, reservation_id, lock=True)
        if row["status"] == "confirmed":
            return reservation(row)
        if row["status"] != "held" or row["expires"] <= time.time():
            raise ValueError("A live hold is required")
        approval = read_admin_approval(row["id"])
        details = reservation(row)
        fields = ("reservation_id", "complaint_id", "technician_id", "start", "end")
        if (not approval or approval.get("decision") != "approved" or not approval.get("approval_id")
                or any(approval.get(key) != details[key] for key in fields)):
            raise ValueError("Matching admin approval is required")
        if not available(db, row["technician_id"]) or row["expires"] <= time.time():
            raise ValueError("Technician unavailable or hold expired")
        return reservation(set_status(db, row["id"], "confirmed", approval["approval_id"]))


@mcp.tool()
def cancel_reservation(reservation_id: str) -> dict:
    """Release a pending hold. A confirmed appointment cannot be cancelled by this tool."""
    with database() as db:
        row = find_reservation(db, reservation_id, lock=True)
        if row["status"] == "confirmed":
            raise ValueError("Cannot release a confirmed appointment")
        if row["status"] == "completed":
            raise ValueError("Cannot release a completed appointment")
        return reservation(set_status(db, row["id"], "cancelled"))


@mcp.tool()
def complete_appointment(reservation_id: str) -> dict:
    """Mark a confirmed appointment as completed when the job is done. Repeating it is harmless."""
    with database() as db:
        row = find_reservation(db, reservation_id, lock=True)
        if row["status"] not in ("confirmed", "completed"):
            raise ValueError("Only a confirmed appointment can be completed")
        return reservation(set_status(db, row["id"], "completed"))


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    mcp.run(transport="streamable-http")
