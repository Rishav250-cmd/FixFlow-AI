"""Run the graph for one complaint and keep its workflow_stage up to date."""

import logging

from fastapi.concurrency import run_in_threadpool

from backend.orchestrator.graph import build_graph
from mcp_servers.complaint.store import database

from .photos import load_photo


log = logging.getLogger(__name__)


def next_stage(node, update):
    """The workflow_stage after a node has finished."""
    if update.get("review"):
        return "needs_admin_review"
    if node == "analyse":
        return "investigating"
    if node == "investigate":
        # route does not exist yet, so a new problem waits at this stage.
        return "investigating" if update["duplicate_of"] else "routing"
    return "done"


def save_stage(state, stage):
    with database() as db:
        db.execute("UPDATE complaints SET workflow_stage = %s, updated_at = now() "
                   "WHERE complaint_id = %s AND cycle_id = %s", (stage, state["complaint_id"], state["cycle_id"]))


def save_failed(state):
    try:
        save_stage(state, "failed")
    except Exception:
        log.exception("The failure of %s could not be saved", state["complaint_id"])


async def run_graph(state):
    """Runs in the background, after the student has the answer. It never raises an error."""
    try:
        async for step in build_graph(load_photo=load_photo).astream(state, stream_mode="updates"):
            for node, update in step.items():
                await run_in_threadpool(save_stage, state, next_stage(node, update))
    except Exception:
        log.exception("The graph failed for %s", state["complaint_id"])
        await run_in_threadpool(save_failed, state)


def fail_interrupted_runs():
    """Runs are not saved yet, so those that were active when the API stopped cannot continue."""
    with database() as db:
        rows = db.execute("UPDATE complaints SET workflow_stage = 'failed', updated_at = now() "
                          "WHERE workflow_stage IN ('analysing', 'investigating') RETURNING complaint_id").fetchall()
    if rows:
        log.warning("Interrupted runs marked as failed: %s", ", ".join(row["complaint_id"] for row in rows))
