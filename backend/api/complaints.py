"""POST /complaints, GET /complaints and GET /complaints/{complaint_id}. See docs/api-contract.md."""

from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, File, Form, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool

from backend.agents.mcp_client import call_tool
from backend.agents.scheduling import ToolError
from backend.orchestrator.state import Category, Level
from data.seed.room_rules import is_valid_room
from mcp_servers.complaint.store import as_json, database

from . import audit, photos as photo_storage
from .auth import CurrentStudent, CurrentUser
from .errors import ApiError, invalid_input
from .runs import save_failed, start_graph


router = APIRouter()
Status = Literal["registered", "assigned", "in_progress", "resolved"]
Stage = Literal["analysing", "investigating", "routing", "scheduling", "awaiting_approval",
                "needs_admin_review", "confirming", "done", "failed"]
LIST_FIELDS = ("complaint_id", "description", "summary", "category", "priority", "is_emergency", "building_id",
               "building_name", "room_number", "status", "resolution", "workflow_stage", "appointment", "due_at",
               "created_at")
# Each role sees only these complaints. The user ID always comes from the login, never the request.
VISIBLE = {"student": "c.student_id = %(me)s", "technician": "c.assigned_technician_id = %(me)s", "admin": "TRUE"}
SELECT = """
    SELECT c.*, b.name AS building_name, d.name AS department_name, original.status AS original_status,
           slot.technician_id AS slot_technician_id, person.name AS slot_technician_name,
           slot.starts_at, slot.ends_at
    FROM complaints c
    JOIN buildings b ON b.building_id = c.building_id
    LEFT JOIN departments d ON d.department_id = c.department_id
    LEFT JOIN complaints original ON original.complaint_id = c.duplicate_of
    LEFT JOIN LATERAL (SELECT * FROM reservations r WHERE r.complaint_id = c.complaint_id
                       AND r.status IN ('confirmed', 'completed') AND c.status <> 'registered'
                       ORDER BY r.created_at DESC LIMIT 1) slot ON TRUE
    LEFT JOIN users person ON person.user_id = slot.technician_id
"""


# Submitting

def read_window(window_start, window_end, problems):
    """Return the two times, or None if there is a problem. Empty means the next 7 days."""
    now = datetime.now(timezone.utc)
    if not window_start and not window_end:
        start = now.replace(second=0, microsecond=0) + timedelta(minutes=2)
        return start, start + timedelta(days=7)
    times = {}
    for name, value in (("window_start", window_start), ("window_end", window_end)):
        if not value:
            problems[name] = "Give both times, or neither."
            continue
        try:
            times[name] = datetime.fromisoformat(value)
            if times[name].utcoffset() is None or times[name].second or times[name].microsecond:
                raise ValueError
        except ValueError:
            problems[name] = "Use a whole minute with an offset, such as 2027-01-04T14:00:00+05:30."
    if "window_start" in problems or "window_end" in problems:
        return None
    start, end = times["window_start"], times["window_end"]
    if start <= now:
        problems["window_start"] = "Choose a time in the future."
    elif not timedelta(0) < end - start <= timedelta(days=7):
        problems["window_end"] = "The end must be after the start, and at most 7 days later."
    return start, end


def check_form(description, building_id, room_number, window_start, window_end):
    """Return the arguments for the create_complaint tool, or raise invalid_input with every problem."""
    problems = {}
    description, building_id = description.strip(), building_id.strip().upper()
    room_number = room_number.strip().upper()
    if not description:
        problems["description"] = "Required"
    elif len(description) > 2000:
        problems["description"] = "Use at most 2000 characters."
    elif "\0" in description:
        problems["description"] = "This text contains a character that cannot be saved."

    building = None
    if "\0" not in building_id:
        with database() as db:
            building = db.execute("SELECT building_id, name, rooms, floors, room_style FROM buildings "
                                  "WHERE building_id = %s", (building_id,)).fetchone()
    if building is None:
        problems["building_id"] = "Choose a building from the list."
    elif room_number and ("\0" in room_number or len(room_number) > 50
                          or building["room_style"] and not is_valid_room(building, room_number)):
        problems["room_number"] = f"{building['name']} does not have this room."

    window = read_window(window_start.strip(), window_end.strip(), problems)
    if problems:
        raise invalid_input(problems)
    return {"description": description, "building_id": building_id, "room_number": room_number,
            "window_start": window[0].isoformat(), "window_end": window[1].isoformat()}


def save_photo_rows(complaint_id, student_id, paths):
    with database() as db:
        for path in paths:
            db.execute("INSERT INTO complaint_photos (complaint_id, kind, storage_path, uploaded_by) "
                       "VALUES (%s, 'before', %s, %s)", (complaint_id, path, student_id))


def first_state(complaint, photo_paths):
    """What the API gives the graph. See docs/graph-design.md, section 4."""
    return {"complaint_id": complaint["complaint_id"], "cycle_id": complaint["cycle_id"],
            "student_id": complaint["student_id"], "description": complaint["description"],
            "photo_paths": photo_paths,
            "location": {"building_id": complaint["building_id"], "room_number": complaint["room_number"]},
            "student_window": {"start": complaint["window_start"], "end": complaint["window_end"]},
            "created_at": complaint["created_at"], "skip_duplicate_check": False}


@router.post("/complaints", status_code=201)
async def submit_complaint(
        request: Request, student: CurrentStudent, background: BackgroundTasks,
        description: Annotated[str, Form()], building_id: Annotated[str, Form()],
        room_number: Annotated[str, Form()] = "", window_start: Annotated[str, Form()] = "",
        window_end: Annotated[str, Form()] = "", photos: Annotated[list[UploadFile], File()] = []):
    values = await run_in_threadpool(check_form, description, building_id, room_number, window_start, window_end)
    uploads = await photo_storage.read_uploads(photos)

    # Photos are stored first. If that fails, no complaint exists and the student can simply try again.
    paths = await run_in_threadpool(photo_storage.save, uploads)
    try:
        complaint = await call_tool("create_complaint", student_id=student["user_id"], **values)
    except ToolError as error:
        await run_in_threadpool(photo_storage.delete, paths)
        raise ApiError("invalid_input", "The complaint could not be saved. Please check the form.", {}) from error
    except Exception:
        await run_in_threadpool(photo_storage.delete, paths)
        raise
    state = first_state(complaint, paths)
    try:
        await run_in_threadpool(save_photo_rows, complaint["complaint_id"], student["user_id"], paths)
    except Exception as error:
        await run_in_threadpool(photo_storage.delete, paths)
        await run_in_threadpool(save_failed, state, error)
        raise

    background.add_task(start_graph, state)  # starts after the answer is sent
    return await run_in_threadpool(read_detail, request, student, complaint["complaint_id"])


# Reading

def list_item(row):
    row["appointment"] = None
    if row["slot_technician_id"]:
        row["appointment"] = as_json({"technician_id": row["slot_technician_id"],
                                      "technician_name": row["slot_technician_name"],
                                      "start": row["starts_at"], "end": row["ends_at"]})
    return as_json({field: row[field] for field in LIST_FIELDS})


def read_detail(request, user, complaint_id):
    with database() as db:
        row = db.execute(f"{SELECT} WHERE c.complaint_id = %(id)s AND {VISIBLE[user['role']]}",
                         {"id": complaint_id, "me": user["user_id"]}).fetchone()
        if row is None:
            # The same answer for "not yours" and "does not exist", so nobody can find out which IDs exist.
            raise ApiError("not_found", "This complaint does not exist.")
        photos = db.execute("SELECT photo_id, kind, created_at FROM complaint_photos WHERE complaint_id = %s "
                            "ORDER BY created_at, photo_id", (complaint_id,)).fetchall()
        linked = db.execute("SELECT complaint_id FROM complaints WHERE duplicate_of = %s ORDER BY complaint_id",
                            (complaint_id,)).fetchall()
    more = as_json({field: row[field] for field in ("resolution_note", "resolved_at", "rating", "feedback",
                                                    "cycle_id", "window_start", "window_end", "remind_at")})
    return {
        **list_item(row),
        "student_window": {"start": more["window_start"], "end": more["window_end"]} if row["window_start"] else None,
        "department": ({"department_id": row["department_id"], "name": row["department_name"]}
                       if row["department_id"] else None),
        "photos": [photo_storage.as_item(request, photo) for photo in photos],
        "duplicate_of": ({"complaint_id": row["duplicate_of"], "status": row["original_status"]}
                         if row["duplicate_of"] else None),
        **{field: more[field] for field in ("resolution_note", "resolved_at", "rating", "feedback", "cycle_id")},
        "admin": ({"student_id": row["student_id"], "severity": row["severity"], "remind_at": more["remind_at"],
                   "linked_complaints": [item["complaint_id"] for item in linked]}
                  if user["role"] == "admin" else None),
    }


@router.get("/complaints")
def list_complaints(user: CurrentUser, status: Status | None = None,
                    building_id: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9_-]{1,20}$")] = None,
                    category: Category | None = None, priority: Level | None = None,
                    workflow_stage: Stage | None = None, page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
                    page_size: Annotated[int, Query(ge=1, le=100)] = 20):
    filters = {"status": status, "building_id": building_id and building_id.upper(), "category": category,
               "priority": priority, "workflow_stage": workflow_stage}
    filters = {name: value for name, value in filters.items() if value is not None}
    where = " AND ".join([VISIBLE[user["role"]], *(f"c.{name} = %({name})s" for name in filters)])
    values = {**filters, "me": user["user_id"], "limit": page_size, "skip": (page - 1) * page_size}
    with database() as db:
        total = db.execute(f"SELECT count(*) AS total FROM complaints c WHERE {where}", values).fetchone()["total"]
        rows = db.execute(f"{SELECT} WHERE {where} ORDER BY c.created_at DESC, c.complaint_id DESC "
                          "LIMIT %(limit)s OFFSET %(skip)s", values).fetchall()
    return {"items": [list_item(row) for row in rows], "page": page, "page_size": page_size, "total": total}


@router.get("/complaints/{complaint_id}")
def get_complaint(request: Request, user: CurrentUser, complaint_id: str):
    return read_detail(request, user, complaint_id.replace("\0", "").upper())


@router.get("/complaints/{complaint_id}/trace")
def get_trace(user: CurrentUser, complaint_id: str, after: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0):
    if user["role"] == "technician":
        raise ApiError("not_allowed", "Only students and admins can do this.")
    complaint_id = complaint_id.replace("\0", "").upper()
    with database() as db:
        row = db.execute(f"SELECT c.workflow_stage FROM complaints c WHERE c.complaint_id = %(id)s "
                         f"AND {VISIBLE[user['role']]}", {"id": complaint_id, "me": user["user_id"]}).fetchone()
        if row is None:
            raise ApiError("not_found", "This complaint does not exist.")
        items = audit.read_trace(db, complaint_id, after, user["role"] == "admin")
    return {"items": items, "last_id": items[-1]["id"] if items else after, "workflow_stage": row["workflow_stage"]}
