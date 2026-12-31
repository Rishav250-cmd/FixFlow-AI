"""Run the graph for one complaint, keep its workflow_stage up to date and continue it after a decision.

Every step is saved in PostgreSQL, so a run continues after a restart. Run only one copy of the API:
at start it continues every unfinished run, and a second copy would do the same work again.
"""

import asyncio
import logging

from fastapi.concurrency import run_in_threadpool
from langgraph.types import Command
from psycopg.types.json import Jsonb

from backend.orchestrator.checkpoints import open_saver
from backend.orchestrator.graph import build_graph
from mcp_servers.complaint.store import as_json, database

from . import audit
from .photos import load_photo


log = logging.getLogger(__name__)
# The workflow_stage while each node works or waits.
STAGE = {"analyse": "analysing", "investigate": "investigating", "link_duplicate": "investigating",
         "route": "routing", "schedule": "scheduling", "approval": "awaiting_approval",
         "admin_review": "needs_admin_review", "confirm": "confirming", "follow_up": "confirming",
         "close": "confirming"}
continued = set()  # runs that were continued at the start. asyncio itself does not keep them alive.


# What the database knows about a run. A run is a dict with at least complaint_id and cycle_id.

def set_stage(db, run, stage):
    db.execute("UPDATE complaints SET workflow_stage = %s, updated_at = now() "
               "WHERE complaint_id = %s AND cycle_id = %s", (stage, run["complaint_id"], run["cycle_id"]))


def save_stage(run, stage):
    with database() as db:
        set_stage(db, run, stage)


def save_failed(run, error=None, step=None):
    """The step is the (name, ID) of the graph step that failed, or None if no step was running."""
    try:
        with database() as db:
            set_stage(db, run, "failed")
            audit.add_failure(db, run, error, step)
    except Exception:
        log.exception("The failure of %s could not be saved", run["complaint_id"])


def save_pause(run, pause):
    """Put the graph's question into the admin's queue. The same pause is never added twice."""
    with database() as db:
        db.execute("INSERT INTO approvals (complaint_id, cycle_id, interrupt_id, kind, proposal) "
                   "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (interrupt_id) DO NOTHING",
                   (run["complaint_id"], run["cycle_id"], pause.id, pause.value["type"], Jsonb(pause.value)))


def find_approval(field, value):
    with database() as db:
        return db.execute(f"SELECT * FROM approvals WHERE {field}::text = %s", (value,)).fetchone()


def mark_resumed(run):
    with database() as db:
        db.execute("UPDATE approvals SET resumed_at = now() WHERE complaint_id = %s AND cycle_id = %s "
                   "AND decided_at IS NOT NULL AND resumed_at IS NULL", (run["complaint_id"], run["cycle_id"]))


def unfinished_runs():
    with database() as db:
        return db.execute("SELECT complaint_id, cycle_id FROM complaints "
                          "WHERE workflow_stage NOT IN ('done', 'failed') ORDER BY complaint_id").fetchall()


# Running

def settings(run):
    return {"configurable": {"thread_id": f"{run['complaint_id']}:{run['cycle_id']}"}}


async def run_graph(run, value=None):
    """Run until the graph ends or pauses for an admin. It never raises an error.

    The value is the admin's answer, or None to continue after the last saved step. A new complaint
    is its own first value.
    """
    step = None  # the one that is running
    try:
        async with open_saver() as saver:
            graph = build_graph(load_photo=load_photo, checkpointer=saver, log_step=audit.log_step)
            # "sync" saves each step before the next one starts.
            async for task in graph.astream(value, settings(run), stream_mode="tasks", durability="sync"):
                if "input" in task:  # a node starts. The other events say that it finished.
                    step = task["name"], task["id"]
                    await run_in_threadpool(save_stage, run, STAGE[task["name"]])
                elif not task["error"]:
                    step = None
            saved = await graph.aget_state(settings(run))
        if saved.interrupts:  # the pause has already set the stage
            await run_in_threadpool(save_pause, run, saved.interrupts[0])
        elif saved.next:
            raise RuntimeError(f"The graph stopped before {', '.join(saved.next)}")
        else:
            await run_in_threadpool(save_stage, run, "done")
    except Exception as error:
        log.exception("The graph failed for %s", run["complaint_id"])
        await run_in_threadpool(save_failed, run, error, step)


async def start_graph(state):
    await run_graph(state, state)


def read_answer(approval):
    """The saved decision in the form the graph expects. See docs/graph-design.md, sections 5 and 6."""
    if approval["kind"] == "admin_review":
        return {"action": approval["action"], "values": approval["review_values"], "reason": approval["reason"]}
    return as_json({"action": approval["action"], "approval_id": approval["approval_id"],
                    "technician_id": approval["technician_id"], "start": approval["starts_at"],
                    "end": approval["ends_at"], "reason": approval["reason"]})


async def resume_graph(approval):
    """Give the saved decision to the paused graph. The answer fits only this pause, never a later one."""
    await run_graph(approval, Command(resume={approval["interrupt_id"]: read_answer(approval)}))
    try:
        await run_in_threadpool(mark_resumed, approval)
    except Exception:
        log.exception("The decision for %s was not marked as used", approval["complaint_id"])


# After a restart

async def continue_run(run):
    await run_graph(run)
    await run_in_threadpool(mark_resumed, run)


async def recover():
    """Find what every unfinished run was doing when the API stopped, and continue it in the background."""
    for run in await run_in_threadpool(unfinished_runs):
        async with open_saver() as saver:
            saved = await build_graph(checkpointer=saver).aget_state(settings(run))
        job = None
        if saved.created_at is None:  # stopped before the first step was saved
            log.warning("The run of %s was lost", run["complaint_id"])
            await run_in_threadpool(save_failed, run)
        elif saved.interrupts:
            await run_in_threadpool(save_pause, run, saved.interrupts[0])
            approval = await run_in_threadpool(find_approval, "interrupt_id", saved.interrupts[0].id)
            if approval["decided_at"]:  # it stopped between the decision and the next step
                job = resume_graph(approval)
        elif saved.next:
            job = continue_run(run)
        else:
            await run_in_threadpool(save_stage, run, "done")
        if job:
            log.info("Continuing the run of %s", run["complaint_id"])
            task = asyncio.create_task(job)
            continued.add(task)
            task.add_done_callback(continued.discard)


async def stop_continued_runs():
    """At shutdown. The next start continues them again."""
    for task in list(continued):
        task.cancel()
    await asyncio.gather(*continued, return_exceptions=True)
