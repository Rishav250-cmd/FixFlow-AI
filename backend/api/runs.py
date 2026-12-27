"""Run the graph for one complaint and keep its workflow_stage up to date."""

import logging

from fastapi.concurrency import run_in_threadpool
from langgraph.checkpoint.memory import InMemorySaver

from backend.orchestrator.graph import build_graph
from mcp_servers.complaint.store import database

from .photos import load_photo


log = logging.getLogger(__name__)
# Paused runs wait here. This is memory only, so a restart loses them. PostgreSQL comes later.
SAVER = InMemorySaver()
# The workflow_stage while each node works or waits.
STAGE = {"analyse": "analysing", "investigate": "investigating", "link_duplicate": "investigating",
         "route": "routing", "schedule": "scheduling", "approval": "awaiting_approval",
         "admin_review": "needs_admin_review", "confirm": "confirming", "follow_up": "confirming",
         "close": "confirming"}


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
    """Runs in the background until the graph ends or pauses for an admin. It never raises an error."""
    graph = build_graph(load_photo=load_photo, checkpointer=SAVER)
    thread_id = f"{state['complaint_id']}:{state['cycle_id']}"
    config = {"configurable": {"thread_id": thread_id}}
    try:
        async for task in graph.astream(state, config, stream_mode="tasks"):
            if "input" in task:  # a node starts. The other events say that it finished.
                await run_in_threadpool(save_stage, state, STAGE[task["name"]])
        if (await graph.aget_state(config)).next:
            return  # paused, and the pause has already set the stage
        await run_in_threadpool(save_stage, state, "done")
    except Exception:
        log.exception("The graph failed for %s", state["complaint_id"])
        await run_in_threadpool(save_failed, state)
    await SAVER.adelete_thread(thread_id)


def fail_interrupted_runs():
    """Runs are kept in memory only, so those that were active or paused when the API stopped are lost."""
    with database() as db:
        rows = db.execute("UPDATE complaints SET workflow_stage = 'failed', updated_at = now() "
                          "WHERE workflow_stage NOT IN ('done', 'failed') RETURNING complaint_id").fetchall()
    if rows:
        log.warning("Interrupted runs marked as failed: %s", ", ".join(row["complaint_id"] for row in rows))
