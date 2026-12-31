"""The audit log of graph steps, and GET /audit-log. See docs/api-contract.md, sections 6 and 9.

Each graph step gets one row when it ends: node_finished, or failed. A step that waits for an admin gets
paused when it stops and resumed when it goes on with the answer.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime

from backend.orchestrator.graph import PAUSES
from mcp_servers.complaint.store import as_json, database

from .auth import current_admin


Event = Literal["node_started", "node_finished", "tool_called", "paused", "resumed", "failed", "logged_in",
                "complaint_created", "decision_made", "status_changed", "photo_added", "feedback_given",
                "duplicate_undone"]
router = APIRouter()
STEP_FAILED = "Something went wrong while we handled your complaint."
WAITING = {"approval": "An admin is checking the proposed repair.",
           "admin_review": "An admin is looking at your complaint."}


# What a step may write. Only fields named here are saved, so a description, an email address, a photo
# or a token can never get in. Written reasons stay in the approvals table.

def pick(values, *names):
    return {name: values[name] for name in names if values and values.get(name) is not None}


def step_result(node, update):
    """Return the details for admins and the message for the student (None: only admins see the step)."""
    if node == "admin_review":
        review = update["review"]
        return ({"step": review["step"], "action": review["action"]},
                "An admin closed your complaint." if review["action"] == "close" else "An admin checked your complaint.")
    if node == "approval":
        decision = update["decision"]
        return (pick(decision, "action", "approval_id", "technician_id", "start", "end"),
                "An admin rejected the complaint." if decision["action"] == "reject" else "An admin approved the repair.")
    if update.get("review"):  # this step could not decide, so the next one is admin_review
        details = {"needs_admin_review": True}
        if node == "schedule":
            details["status"] = update["scheduling_result"]["status"]
        return details, None
    if node == "analyse":
        analysis = update["analysis"]
        return (pick(analysis, "category", "severity", "is_emergency", "confidence"),
                f"We read your complaint. Category: {analysis['category']}.")
    if node == "investigate":
        similar = [row["complaint_id"] for row in update["similar_complaints"]]
        return ({"similar_complaints": similar, **pick(update, "duplicate_of", "recurring_count")},
                "We looked for similar complaints.")
    if node == "link_duplicate":
        return pick(update, "outcome"), "Someone already reported this problem, so we linked the two complaints."
    if node == "route":
        return (pick(update["routing"], "department_id", "priority", "duration_minutes"),
                "We chose the department for the repair.")
    if node == "schedule":
        result = update["scheduling_result"]
        return ({"status": result["status"],
                 **pick(result["reservation"], "reservation_id", "technician_id", "start", "end")},
                "We looked for a time for the repair.")  # the time itself is secret until it is approved
    if node == "confirm":
        if update["assignment"] is None:
            return {"booked": False}, "The chosen time is no longer free. We are looking for another one."
        return ({"booked": True, **pick(update["assignment"], "reservation_id", "technician_id", "start", "end")},
                "The repair is booked.")
    if node == "close":
        return pick(update, "outcome"), "Your complaint is closed."
    return pick(update, "outcome"), None


# Writing

def add_step(db, run, node, event, step_id, details, message):
    """Add one row, unless this step already has it. A step can run again after a restart, with the same ID."""
    # The lock makes a second writer for this complaint wait, so it sees the first one's row.
    db.execute("SELECT 1 FROM complaints WHERE complaint_id = %s FOR UPDATE", (run["complaint_id"],))
    db.execute("""
        INSERT INTO audit_log (complaint_id, cycle_id, actor_type, actor_id, event, public_message, details)
        SELECT %(complaint)s, %(cycle)s, %(type)s, %(node)s, %(event)s, %(message)s, %(details)s
        WHERE NOT EXISTS (SELECT 1 FROM audit_log WHERE complaint_id = %(complaint)s AND event = %(event)s
                          AND details->>'step_id' = %(step)s)
    """, {"complaint": run["complaint_id"], "cycle": run["cycle_id"], "type": "agent" if step_id else "system",
          "node": node, "event": event, "message": message, "step": step_id,
          "details": Jsonb({**details, "step_id": step_id} if step_id else details)})


def save_step(run, node, step_id, update):
    if update is None:
        event, details, message = "paused", {}, WAITING[node]
    else:
        event = "resumed" if node in PAUSES else "node_finished"
        details, message = step_result(node, update)
    with database() as db:
        add_step(db, run, node, event, step_id, details, message)


async def log_step(run, node, step_id, update):
    """The graph calls this when a step ends. The update is None if the step now waits for an admin."""
    await run_in_threadpool(save_step, run, node, step_id, update)


def add_failure(db, run, error, step=None):
    """The step is None if the run failed outside a step. Only the kind of error is saved, because its
    text can contain an address or a password."""
    node, step_id = step or ("graph", None)
    add_step(db, run, node, "failed", step_id, {"error": type(error).__name__ if error else "RunLost"}, STEP_FAILED)


# Reading

def read_trace(db, complaint_id, after, is_admin):
    """The graph steps of one complaint. The caller has checked that the user may see it."""
    rows = db.execute("SELECT id, created_at, cycle_id, actor_id AS node, event, public_message AS message, details "
                      "FROM audit_log WHERE complaint_id = %s AND id > %s AND actor_type <> 'user' "
                      "AND (%s OR public_message IS NOT NULL) ORDER BY id LIMIT 100",
                      (complaint_id, after, is_admin)).fetchall()
    return [as_json({**row, "details": row["details"] if is_admin else None}) for row in rows]


@router.get("/audit-log", dependencies=[Depends(current_admin)])
def list_audit_log(complaint_id: Annotated[str | None, Query(pattern=r"^[A-Za-z]{2}-\d{1,9}$")] = None,
                   actor_id: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9_]{1,40}$")] = None,
                   event: Event | None = None,
                   start: Annotated[AwareDatetime | None, Query(alias="from")] = None,
                   end: Annotated[AwareDatetime | None, Query(alias="to")] = None,
                   page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
                   page_size: Annotated[int, Query(ge=1, le=100)] = 20):
    values = {"complaint_id": complaint_id and complaint_id.upper(), "actor_id": actor_id, "event": event,
              "start": start, "end": end}
    checks = {"complaint_id": "complaint_id = %(complaint_id)s", "actor_id": "lower(actor_id) = lower(%(actor_id)s)",
              "event": "event = %(event)s", "start": "created_at >= %(start)s", "end": "created_at <= %(end)s"}
    where = " AND ".join(["TRUE", *(check for name, check in checks.items() if values[name] is not None)])
    values.update(limit=page_size, skip=(page - 1) * page_size)
    with database() as db:
        total = db.execute(f"SELECT count(*) AS total FROM audit_log WHERE {where}", values).fetchone()["total"]
        rows = db.execute("SELECT id, created_at, complaint_id, cycle_id, actor_type, actor_id, event, details "
                          f"FROM audit_log WHERE {where} ORDER BY id DESC LIMIT %(limit)s OFFSET %(skip)s",
                          values).fetchall()
    return {"items": [as_json(row) for row in rows], "page": page, "page_size": page_size, "total": total}
