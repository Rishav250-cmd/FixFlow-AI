"""Technicians and their free slots, for the admin who changes a proposal. See docs/api-contract.md, section 7."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool

from backend.agents.mcp_client import call_tool
from mcp_servers.complaint.store import database

from .auth import current_admin
from .complaints import read_window
from .errors import ApiError, invalid_input


router = APIRouter(prefix="/technicians", dependencies=[Depends(current_admin)])


@router.get("")
def list_technicians(department_id: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9_-]{1,20}$")] = None):
    """active_jobs comes from the shared database, so it also counts the newest bookings."""
    with database() as db:
        rows = db.execute("""
            SELECT t.technician_id, u.name, t.department_id, t.specialization, t.availability,
                   (SELECT count(*) FROM complaints c WHERE c.assigned_technician_id = t.technician_id
                    AND c.status IN ('assigned', 'in_progress')) AS active_jobs
            FROM technicians t JOIN users u ON u.user_id = t.technician_id
            WHERE %(department)s::text IS NULL OR t.department_id = %(department)s
            ORDER BY t.technician_id
        """, {"department": department_id and department_id.upper()}).fetchall()
    return {"items": rows}


def check_technician(technician_id):
    with database() as db:
        if not db.execute("SELECT 1 FROM technicians WHERE technician_id = %s", (technician_id,)).fetchone():
            raise ApiError("not_found", "This technician does not exist.")


@router.get("/{technician_id}/slots")
async def list_slots(technician_id: str, window_start: str, window_end: str,
                     duration_minutes: Annotated[int, Query(ge=1, le=480)]):
    technician_id = technician_id.replace("\0", "").strip().upper()
    await run_in_threadpool(check_technician, technician_id)
    problems = {}
    window = read_window(window_start or "missing", window_end or "missing", problems)
    if problems:
        raise invalid_input(problems)
    slots = await call_tool("get_available_slots", technician_id=technician_id, window_start=window[0].isoformat(),
                            window_end=window[1].isoformat(), duration_minutes=duration_minutes)
    return {"items": slots}
