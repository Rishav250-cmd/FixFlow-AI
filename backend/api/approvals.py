"""The admin's approval queue. Every route here is for admins only. See docs/api-contract.md, section 7.

NOT CONNECTED YET: the graph does not save its pauses in the approvals table, so the queue is empty,
and a decision cannot be saved.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from mcp_servers.complaint.store import as_json, database

from .auth import current_admin
from .errors import ApiError


# The check is on the router, so a route that is added later cannot forget it.
router = APIRouter(prefix="/approvals", dependencies=[Depends(current_admin)])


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


@router.post("/{approval_id}/decision", status_code=202)
def decide(approval_id: str):
    """PLACEHOLDER. It checks the role and changes nothing. Saving a decision comes with the approval step."""
    with database() as db:
        row = db.execute("SELECT decided_at FROM approvals WHERE approval_id::text = %s",
                         (approval_id.replace("\0", "").lower(),)).fetchone()
    if row is None:
        raise ApiError("not_found", "This approval does not exist.")
    raise ApiError("wrong_state", "Decisions cannot be saved yet. Nothing was changed.")
