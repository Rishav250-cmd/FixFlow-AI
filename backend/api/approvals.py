"""The admin's approval queue. Every route here is for admins only. See docs/api-contract.md, section 7."""

import json
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.orchestrator.state import Category, Level
from mcp_servers.complaint.store import as_json, database

from . import runs
from .auth import CurrentAdmin, current_admin
from .complaints import read_window
from .errors import ApiError, invalid_input


ACTIONS = {"approval": ("approve", "edit", "reject"), "admin_review": ("continue", "close")}
# The check is on the router, so a route that is added later cannot forget it.
router = APIRouter(prefix="/approvals", dependencies=[Depends(current_admin)])


# The queue

def queue_item(row):
    decided = as_json({"action": row["action"], "decided_by": row["decided_by"], "decided_at": row["decided_at"],
                       "technician_id": row["technician_id"], "start": row["starts_at"], "end": row["ends_at"],
                       "values": row["review_values"], "reason": row["reason"]})
    return {**as_json({"approval_id": row["approval_id"], "kind": row["kind"], "complaint_id": row["complaint_id"],
                       "description": row["description"], "building_name": row["building_name"],
                       "room_number": row["room_number"], "is_emergency": row["is_emergency"],
                       "priority": row["priority"], "waiting_since": row["created_at"], "proposal": row["proposal"]}),
            "decision": decided if row["action"] else None}


@router.get("")
def list_approvals(state: Literal["pending", "decided"] = "pending",
                   kind: Literal["approval", "admin_review"] | None = None,
                   page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
                   page_size: Annotated[int, Query(ge=1, le=100)] = 20):
    where = "(a.decided_at IS NULL) = %(pending)s AND (%(kind)s::text IS NULL OR a.kind = %(kind)s)"
    values = {"pending": state == "pending", "kind": kind, "limit": page_size, "skip": (page - 1) * page_size}
    with database() as db:
        total = db.execute(f"SELECT count(*) AS total FROM approvals a WHERE {where}", values).fetchone()["total"]
        rows = db.execute(f"""
            SELECT a.*, c.description, c.room_number, c.is_emergency, c.priority, b.name AS building_name
            FROM approvals a
            JOIN complaints c ON c.complaint_id = a.complaint_id
            JOIN buildings b ON b.building_id = c.building_id
            WHERE {where}
            ORDER BY c.is_emergency DESC, array_position(ARRAY['high', 'medium', 'low'], c.priority),
                     a.created_at, a.approval_id
            LIMIT %(limit)s OFFSET %(skip)s
        """, values).fetchall()
    return {"items": [queue_item(row) for row in rows], "page": page, "page_size": page_size, "total": total}


# Deciding

class Decision(BaseModel):
    action: Literal["approve", "edit", "reject", "continue", "close"]
    technician_id: str | None = None
    start: str | None = None
    end: str | None = None
    values: dict | None = None
    reason: str | None = Field(None, max_length=500)


class Values(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AnalysisValues(Values):
    category: Category
    severity: Level
    summary: str = Field(min_length=1, max_length=200)
    is_emergency: bool


class DuplicateValues(Values):
    duplicate_of: str | None = Field(pattern=r"^[A-Za-z]{2}-\d{1,9}$")


class RoutingValues(Values):
    department_id: str
    priority: Level


class Window(Values):
    start: str
    end: str


class WindowValues(Values):
    student_window: Window


class ReleaseValues(Values):
    release_hold: Literal[True]


def check_edit(db, decision):
    """Return the technician and time the admin chose. The Scheduling server checks later that they are free."""
    problems, times = {}, {}
    technician = (decision.technician_id or "").strip().upper()
    row = db.execute("SELECT availability FROM technicians WHERE technician_id = %s", (technician,)).fetchone()
    if row is None or row["availability"] != "available":
        problems["technician_id"] = "Choose an available technician."
    for name in ("start", "end"):
        try:
            times[name] = datetime.fromisoformat(getattr(decision, name) or "")
            if times[name].utcoffset() is None or times[name].second or times[name].microsecond:
                raise ValueError
        except ValueError:
            problems[name] = "Use a whole minute with an offset, such as 2027-01-04T14:00:00+05:30."
    if len(times) == 2 and not problems.keys() & {"start", "end"}:
        if times["start"] <= datetime.now(timezone.utc):
            problems["start"] = "Choose a time in the future."
        elif not timedelta(0) < times["end"] - times["start"] <= timedelta(hours=8):
            problems["end"] = "The end must be after the start, and at most 8 hours later."
    if problems:
        raise invalid_input(problems)
    return technician, times["start"], times["end"]


def check_values(db, proposal, values):
    """Check the admin's answer for the step that failed. See the table in docs/api-contract.md, section 7."""
    form = {"analyse": AnalysisValues, "investigate": DuplicateValues, "route": RoutingValues,
            "schedule": ReleaseValues if proposal["reservation"] else WindowValues}[proposal["step"]]
    try:
        checked = form.model_validate(values or {}).model_dump()
    except ValidationError as error:
        raise invalid_input({str(problem["loc"][0]): problem["msg"] for problem in error.errors()}) from error
    if form is DuplicateValues and checked["duplicate_of"]:
        checked["duplicate_of"] = checked["duplicate_of"].upper()
    if form is RoutingValues:
        checked["department_id"] = checked["department_id"].upper()
        if not db.execute("SELECT 1 FROM departments WHERE department_id = %s",
                          (checked["department_id"],)).fetchone():
            raise invalid_input({"department_id": "Choose a department from the list."})
    if form is WindowValues:
        problems, window = {}, checked["student_window"]
        times = read_window(window["start"] or "missing", window["end"] or "missing", problems)
        if problems:
            raise invalid_input({"student_window": next(iter(problems.values()))})
        checked["student_window"] = {"start": times[0].isoformat(), "end": times[1].isoformat()}
    return checked


@router.post("/{approval_id}/decision", status_code=202)
def decide(approval_id: str, decision: Decision, admin: CurrentAdmin, background: BackgroundTasks):
    """Save the decision, then continue the graph in the background. Only the first answer counts."""
    if "\\u0000" in json.dumps(decision.model_dump()):
        raise invalid_input({"action": "The answer contains a character that cannot be saved."})
    action, reason = decision.action, (decision.reason or "").strip() or None
    with database() as db:
        # The lock makes a second click wait here. Then it sees that the first one has decided.
        row = db.execute("SELECT * FROM approvals WHERE approval_id::text = %s FOR UPDATE",
                         (approval_id.replace("\0", "").lower(),)).fetchone()
        if row is None:
            raise ApiError("not_found", "This approval does not exist.")
        if row["decided_at"]:
            raise ApiError("already_decided", "Someone has already decided this.")
        if action not in ACTIONS[row["kind"]]:
            raise invalid_input({"action": f"Use one of these: {', '.join(ACTIONS[row['kind']])}."})
        if action in ("reject", "close") and not reason:
            raise invalid_input({"reason": "Required"})

        technician = start = end = values = None
        if action == "approve":  # exactly what the admin saw in the queue
            booking = row["proposal"]["reservation"]
            technician, start, end = booking["technician_id"], booking["start"], booking["end"]
        elif action == "edit":
            technician, start, end = check_edit(db, decision)
        elif action == "continue":
            values = check_values(db, row["proposal"], decision.values)
        row = db.execute("""
            UPDATE approvals SET action = %s, technician_id = %s, starts_at = %s, ends_at = %s, review_values = %s,
                                 reason = %s, decided_by = %s, decided_at = now()
            WHERE approval_id = %s RETURNING *
        """, (action, technician, start, end, None if values is None else Jsonb(values), reason, admin["user_id"],
              row["approval_id"])).fetchone()
        # In the same transaction, so there is never a decision without a record of it.
        saved = as_json({"approval_id": row["approval_id"], "kind": row["kind"], "action": action,
                         "technician_id": technician, "start": row["starts_at"], "end": row["ends_at"],
                         "values": values, "reason": reason})
        db.execute("INSERT INTO audit_log (complaint_id, cycle_id, actor_type, actor_id, event, details) "
                   "VALUES (%s, %s, 'user', %s, 'decision_made', %s)",
                   (row["complaint_id"], row["cycle_id"], admin["user_id"], Jsonb(saved)))
    background.add_task(runs.resume_graph, row)  # starts after the answer is sent
    return {"approval_id": str(row["approval_id"]), "complaint_id": row["complaint_id"], "action": action}
