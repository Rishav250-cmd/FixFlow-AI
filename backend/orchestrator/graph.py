"""The complaint graph: every node and edge from docs/graph-design.md, section 3.

Only an admin's decision leads to confirm, and the Scheduling server checks that decision again.
The emergency fast-path is left out, as the design says.

Update the picture in docs/graph-diagram.md with:  python -m backend.orchestrator.graph
"""

import logging
from contextlib import nullcontext
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import get_runtime
from langgraph.types import RetryPolicy, interrupt

from backend.agents.analysis import analyse
from backend.agents.investigation import investigate
from backend.agents.mcp_client import call_tool
from backend.agents.routing import REPAIR_MINUTES, route
from backend.agents.scheduling import ToolError
from backend.agents.scheduling_client import scheduling_node

from .state import ComplaintState


DIAGRAM = Path(__file__).resolve().parents[2] / "docs" / "graph-diagram.md"
PAUSES = ("approval", "admin_review")
# How long a repair may take, counted from the complaint. Starting values for the team to agree.
TIME_LIMITS = {"high": timedelta(hours=24), "medium": timedelta(hours=72), "low": timedelta(days=7)}
log = logging.getLogger(__name__)


# Nodes

async def link_duplicate(state: ComplaintState, *, call=call_tool):
    """Link the complaint to the original one and tell the student. Safe to run again."""
    complaint_id = state["complaint_id"]
    try:
        await call("link_duplicate", complaint_id=complaint_id, duplicate_of=state["duplicate_of"])
    except ToolError:
        # The original was finished or linked itself since investigate ran, so an admin decides.
        return {"duplicate_of": None,
                "review": {"step": "investigate", "reason": "The original complaint can no longer be linked."}}
    # The event ID is the same on a retry, so the student is told only once.
    await call("create_in_app_notification", event_id=f"duplicate-{complaint_id}-{state['cycle_id']}",
               complaint_id=complaint_id, recipient_id=state["student_id"], kind="status_update")
    return {"outcome": "duplicate", "review": None}


async def schedule(state: ComplaintState, *, call=call_tool):
    """The Scheduling agent. It only holds a slot for 15 minutes. It cannot confirm one."""
    return await scheduling_node(state, connect=lambda: nullcontext(call))


async def approval(state: ComplaintState):
    """PAUSE until an admin answers. This node does nothing else, because it runs again on resume."""
    routing, scheduling = state["routing"], state["scheduling_result"]
    decision = interrupt({
        "type": "approval", "complaint_id": state["complaint_id"], "summary": state["analysis"]["summary"],
        "priority": routing["priority"], "location": state["location"],
        "recurring_count": state["recurring_count"], "similar_complaints": state["similar_complaints"],
        "routing_reason": routing["reason"], "scheduling_reason": scheduling["reason"],
        "reservation": scheduling["reservation"], "notice": state.get("notice")})
    return {"decision": decision, "notice": None}


async def admin_review(state: ComplaintState, *, call=call_tool):
    """PAUSE until an admin fixes what the graph could not decide, then save the admin's values."""
    review, complaint_id = state["review"], state["complaint_id"]
    reservation = (state.get("scheduling_result") or {}).get("reservation")
    answer = interrupt({
        "type": "admin_review", "complaint_id": complaint_id, "step": review["step"], "reason": review["reason"],
        "similar_complaints": state.get("similar_complaints") or [], "reservation": reservation})

    # Everything below runs only after the pause.
    update = {"review": {**review, "action": answer["action"], "admin_reason": answer.get("reason")}}
    if answer["action"] == "close":
        return update
    if answer["action"] != "continue":
        raise ValueError(f"Unknown action: {answer['action']}")
    values, step = answer["values"], review["step"]
    if step == "analyse":
        analysis = {key: values[key] for key in ("category", "severity", "summary", "is_emergency")}
        await call("save_analysis", complaint_id=complaint_id, **analysis)
        update["analysis"] = {**analysis, "confidence": 1.0}
    elif step == "investigate":
        update["duplicate_of"] = values["duplicate_of"]
    elif step == "route":
        chosen = {key: values[key] for key in ("department_id", "priority")}
        await call("save_routing", complaint_id=complaint_id, **chosen)
        update["routing"] = {**chosen, "reason": "Chosen by an admin",
                             "duration_minutes": REPAIR_MINUTES.get(chosen["department_id"], 30)}
    elif values.get("release_hold"):
        await call("cancel_reservation", reservation_id=reservation["reservation_id"])
    else:
        update["student_window"] = values["student_window"]
    return update


async def confirm(state: ComplaintState, *, call=call_tool):
    """Book what the admin approved, create the job and tell both people. Safe to run again.

    The Scheduling server checks the saved approval itself, so nothing can be booked without one.
    """
    complaint_id, decision = state["complaint_id"], state.get("decision")
    booking = await call("get_active_reservation", complaint_id=complaint_id)
    if booking["status"] != "confirmed":  # otherwise an earlier try already booked it
        if booking["status"] == "held" and not is_same_slot(booking, decision):
            await call("cancel_reservation", reservation_id=booking["reservation_id"])
            booking = {"status": "none"}
        try:
            if booking["status"] == "none":  # the hold ran out, or the admin chose another slot
                booking = await call("reserve_appointment_slot", complaint_id=complaint_id,
                                     **{key: decision[key] for key in ("technician_id", "start", "end")})
            booking = await call("confirm_appointment", reservation_id=booking["reservation_id"])
        except ToolError as error:
            if "approval is required" in str(error):
                raise  # not a lost slot: the saved approval does not fit, so nothing may continue
            log.warning("The approved slot for %s could not be booked: %s", complaint_id, error)
            if booking["status"] == "held":
                await call("cancel_reservation", reservation_id=booking["reservation_id"])
            return {"assignment": None, "decision": None,
                    "notice": "The approved slot could not be booked. Please check the new proposal."}

    job = await call("create_assignment", reservation_id=booking["reservation_id"])
    for recipient_id, email in job["recipients"].items():
        # The event ID is the same on a retry, so nobody is told twice.
        event = {"event_id": f"assigned-{booking['reservation_id']}", "complaint_id": complaint_id,
                 "recipient_id": recipient_id, "kind": "assignment_confirmed"}
        await call("create_in_app_notification", **event)
        await call("send_email_notification", **event, email=email)
    return {"assignment": {**{key: booking[key] for key in ("reservation_id", "technician_id", "start", "end")},
                           "decided_by": job["decided_by"]}, "notice": None}


def is_same_slot(booking, decision):
    return booking["technician_id"] == decision["technician_id"] and all(
        datetime.fromisoformat(booking[key]) == datetime.fromisoformat(decision[key]) for key in ("start", "end"))


async def follow_up(state: ComplaintState, *, call=call_tool):
    """Save the deadline and who gets the reminders. The follow-up worker checks them later."""
    assignment = state["assignment"]
    end = datetime.fromisoformat(assignment["end"])
    due = max(datetime.fromisoformat(state["created_at"]) + TIME_LIMITS[state["routing"]["priority"]],
              end + timedelta(hours=1))
    await call("set_follow_up_plan", complaint_id=state["complaint_id"], cycle_id=state["cycle_id"],
               due_at=due.isoformat(), remind_at=end.isoformat(),
               reminder_recipient_id=assignment["technician_id"], escalation_recipient_id=assignment["decided_by"])
    return {"outcome": "assigned"}


async def close(state: ComplaintState, *, call=call_tool):
    """An admin rejected the complaint: release the hold, save the reason and tell the student."""
    complaint_id, review = state["complaint_id"], state.get("review") or {}
    reason = review["admin_reason"] if review.get("action") == "close" else state["decision"]["reason"]
    booking = await call("get_active_reservation", complaint_id=complaint_id)
    if booking["status"] == "held":
        await call("cancel_reservation", reservation_id=booking["reservation_id"])
    await call("close_complaint", complaint_id=complaint_id, reason=reason)
    await call("create_in_app_notification", event_id=f"closed-{complaint_id}-{state['cycle_id']}",
               complaint_id=complaint_id, recipient_id=state["student_id"], kind="status_update")
    return {"outcome": "rejected"}


# Branches. Each one reads the state and names the next node.

def after_analyse(state):
    return "admin_review" if state["review"] else "investigate"


def after_investigate(state):
    if state["review"]:
        return "admin_review"
    return "link_duplicate" if state["duplicate_of"] else "route"


def after_link_duplicate(state):
    return "admin_review" if state["review"] else END


def after_route(state):
    return "admin_review" if state["review"] else "schedule"


def after_schedule(state):
    if state["review"]:
        return "admin_review"
    return {"awaiting_approval": "approval", "already_confirmed": "confirm"}[state["scheduling_result"]["status"]]


def after_approval(state):
    # Any other answer is an error, so only an admin's yes can lead to confirm.
    return {"approve": "confirm", "edit": "confirm", "reject": "close"}[state["decision"]["action"]]


def after_admin_review(state):
    if state["review"]["action"] == "close":
        return "close"
    if state["review"]["step"] == "investigate":
        return "link_duplicate" if state["duplicate_of"] else "route"
    return {"analyse": "investigate", "route": "schedule", "schedule": "schedule"}[state["review"]["step"]]


def after_confirm(state):
    return "follow_up" if state["assignment"] else "schedule"


def with_log(name, node, log_step):
    """Report each result before LangGraph saves it. After a crash in between, the step runs again with the
    same ID, so log_step can skip what it already has. An error is not reported here: it may be retried."""
    async def run(state: ComplaintState):
        step_id = get_runtime().execution_info.task_id
        try:
            update = await node(state)
        except GraphInterrupt:
            await log_step(state, name, step_id, None)
            raise
        await log_step(state, name, step_id, update)
        return update
    return run


def build_graph(*, model=None, call=call_tool, load_photo=None, checkpointer=None, log_step=None):
    """The checkpointer keeps paused runs. The API uses PostgreSQL. The default, memory, is for tests.

    log_step(state, node name, step ID, update) is called when a step ends. The update is None at a pause.
    """
    builder = StateGraph(ComplaintState)
    for name, node in {
        "analyse": partial(analyse, model=model, call=call, load_photo=load_photo),
        "investigate": partial(investigate, model=model, call=call),
        "link_duplicate": partial(link_duplicate, call=call),
        "route": partial(route, model=model, call=call),
        "schedule": partial(schedule, call=call),
        "approval": approval,
        "admin_review": partial(admin_review, call=call),
        "confirm": partial(confirm, call=call),
        "follow_up": partial(follow_up, call=call),
        "close": partial(close, call=call),
    }.items():
        if log_step:
            node = with_log(name, node, log_step)
        builder.add_node(name, node, retry_policy=RetryPolicy(max_attempts=3))

    builder.add_edge(START, "analyse")
    builder.add_conditional_edges("analyse", after_analyse, ["investigate", "admin_review"])
    builder.add_conditional_edges("investigate", after_investigate, ["route", "link_duplicate", "admin_review"])
    builder.add_conditional_edges("link_duplicate", after_link_duplicate, [END, "admin_review"])
    builder.add_conditional_edges("route", after_route, ["schedule", "admin_review"])
    builder.add_conditional_edges("schedule", after_schedule, ["approval", "confirm", "admin_review"])
    builder.add_conditional_edges("approval", after_approval, ["confirm", "close"])
    builder.add_conditional_edges("admin_review", after_admin_review,
                                  ["investigate", "link_duplicate", "route", "schedule", "close"])
    builder.add_conditional_edges("confirm", after_confirm, ["follow_up", "schedule"])
    builder.add_edge("follow_up", END)
    builder.add_edge("close", END)
    return builder.compile(checkpointer=checkpointer or InMemorySaver())


def diagram():
    """The page docs/graph-diagram.md, drawn from the real graph."""
    return f"""# Graph diagram

Made from the code by `python -m backend.orchestrator.graph`. Do not edit it by hand.

**Yellow** nodes pause and wait for an admin.

```mermaid
{build_graph().get_graph().draw_mermaid().strip()}
	classDef pause fill:#fde68a
	class {','.join(PAUSES)} pause
```
"""


if __name__ == "__main__":
    DIAGRAM.write_text(diagram(), encoding="utf-8")
    print(f"Saved {DIAGRAM}")
