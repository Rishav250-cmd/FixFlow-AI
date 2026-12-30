"""What a technician does with a job: start it, finish it and add a photo. See docs/api-contract.md, section 5."""

import asyncio
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, File, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from backend.agents.mcp_client import call_tool
from mcp_servers.complaint.store import as_json, database

from . import photos as photo_storage
from .auth import CurrentTechnician
from .errors import ApiError, invalid_input


log = logging.getLogger(__name__)
router = APIRouter()
BEFORE = {"in_progress": "assigned", "resolved": "in_progress"}  # the only two steps a technician can take
RETRY_SECONDS = 1


class StatusUpdate(BaseModel):
    status: Literal["in_progress", "resolved"]
    note: str | None = Field(None, max_length=500)


def find_job(db, technician, complaint_id, allowed):
    """Lock the technician's own complaint. The status must be one of the allowed ones."""
    job = db.execute("""
        SELECT complaint_id, cycle_id, status, follow_up_claimed_until > now() AS is_claimed
        FROM complaints WHERE complaint_id = %s AND assigned_technician_id = %s FOR UPDATE
    """, (complaint_id.replace("\0", "").upper(), technician["user_id"])).fetchone()
    if job is None:  # the same answer for someone else's job
        raise ApiError("not_found", "This complaint does not exist.")
    if job["status"] not in allowed:
        raise ApiError("wrong_state", f"This is not possible while the job is {job['status'].replace('_', ' ')}.")
    return job


def find_job_to_update(db, technician, complaint_id, status):
    job = find_job(db, technician, complaint_id, (BEFORE[status],))
    if job["is_claimed"]:
        raise ApiError("busy_try_again", "This complaint is being checked. Please try again in a few seconds.")
    return job


def add_to_audit_log(db, job, technician, event, details):
    db.execute("INSERT INTO audit_log (complaint_id, cycle_id, actor_type, actor_id, event, details) "
               "VALUES (%s, %s, 'user', %s, %s, %s)",
               (job["complaint_id"], job["cycle_id"], technician["user_id"], event, Jsonb(details)))


def find_booking(technician, complaint_id):
    """Check that the job can be finished and return its reservation ID. Old seed jobs have none."""
    with database() as db:
        job = find_job_to_update(db, technician, complaint_id, "resolved")
        booking = db.execute("SELECT reservation_id::text AS id FROM reservations WHERE complaint_id = %s "
                             "AND status IN ('confirmed', 'completed') ORDER BY created_at DESC LIMIT 1",
                             (job["complaint_id"],)).fetchone()
    return booking and booking["id"]


def save_status(technician, complaint_id, status, note):
    """Return the complaint, and every complaint that was resolved by this, including linked duplicates."""
    with database() as db:
        job = find_job_to_update(db, technician, complaint_id, status)
        resolved, time = [], "started_at"
        if status == "in_progress":
            db.execute("UPDATE complaints SET status = 'in_progress', updated_at = now() WHERE complaint_id = %s",
                       (job["complaint_id"],))
        else:
            time = "completed_at"
            resolved = db.execute("""
                UPDATE complaints SET status = 'resolved', resolution = 'repaired', resolution_note = %s,
                                      resolved_at = now(), updated_at = now()
                WHERE complaint_id = %s OR (duplicate_of = %s AND status <> 'resolved')
                RETURNING complaint_id, student_id, cycle_id
            """, (note, job["complaint_id"], job["complaint_id"])).fetchall()
        db.execute(f"UPDATE assignments SET {time} = now() WHERE {time} IS NULL AND reservation_id IN (SELECT "
                   "reservation_id FROM reservations WHERE complaint_id = %s AND status IN ('confirmed', 'completed'))",
                   (job["complaint_id"],))
        add_to_audit_log(db, job, technician, "status_changed",
                         {"from": BEFORE[status], "to": status, "note": note if resolved else None})
        saved = db.execute("SELECT complaint_id, status, resolution, resolved_at FROM complaints "
                           "WHERE complaint_id = %s", (job["complaint_id"],)).fetchone()
    return as_json(saved), resolved


async def tell_students(resolved):
    """The repair is already saved, so a failure here is only logged. The student also sees the new status."""
    for complaint in resolved:
        if complaint["student_id"] is None:  # an old seed complaint
            continue
        for attempt in range(3):
            try:
                # The event ID is the same on a retry, so nobody is told twice.
                await call_tool("create_in_app_notification", complaint_id=complaint["complaint_id"],
                                event_id=f"resolved-{complaint['complaint_id']}-{complaint['cycle_id']}",
                                recipient_id=complaint["student_id"], kind="status_update")
                break
            except Exception:
                log.exception("The student of %s was not told (try %d)", complaint["complaint_id"], attempt + 1)
                await asyncio.sleep(RETRY_SECONDS)


@router.patch("/complaints/{complaint_id}/status")
async def update_status(complaint_id: str, update: StatusUpdate, technician: CurrentTechnician,
                        background: BackgroundTasks):
    note = (update.note or "").strip() or None
    if note and "\0" in note:
        raise invalid_input({"note": "This text contains a character that cannot be saved."})
    if update.status == "resolved":
        # The booking first: if anything fails after it, the technician can repeat the request safely.
        booking = await run_in_threadpool(find_booking, technician, complaint_id)
        if booking:
            await call_tool("complete_appointment", reservation_id=booking)
    saved, resolved = await run_in_threadpool(save_status, technician, complaint_id, update.status, note)
    background.add_task(tell_students, resolved)  # starts after the answer is sent
    return saved


def check_photo_state(technician, complaint_id):
    with database() as db:
        find_job(db, technician, complaint_id, ("in_progress", "resolved"))


def save_photo(technician, complaint_id, path):
    with database() as db:
        job = find_job(db, technician, complaint_id, ("in_progress", "resolved"))
        photo = db.execute("INSERT INTO complaint_photos (complaint_id, kind, storage_path, uploaded_by) "
                           "VALUES (%s, 'after', %s, %s) RETURNING photo_id, kind, created_at",
                           (job["complaint_id"], path, technician["user_id"])).fetchone()
        add_to_audit_log(db, job, technician, "photo_added", {"photo_id": str(photo["photo_id"]), "kind": "after"})
    return photo


@router.post("/complaints/{complaint_id}/photos", status_code=201)
async def add_photo(request: Request, complaint_id: str, technician: CurrentTechnician,
                    photo: Annotated[UploadFile, File()]):
    await run_in_threadpool(check_photo_state, technician, complaint_id)
    uploads = await photo_storage.read_uploads([photo])
    if not uploads:
        raise invalid_input({"photo": "Required"})
    paths = await run_in_threadpool(photo_storage.save, uploads)
    try:
        row = await run_in_threadpool(save_photo, technician, complaint_id, paths[0])
    except Exception:
        await run_in_threadpool(photo_storage.delete, paths)
        raise
    return photo_storage.as_item(request, row)
