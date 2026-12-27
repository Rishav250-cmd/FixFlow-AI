"""The complaint graph. The design is in docs/graph-design.md, section 3.

Built so far: analyse -> investigate -> link_duplicate. A new problem ends after investigate,
because route and the later nodes are not connected yet. admin_review does not pause yet either:
the run ends and the API marks the complaint as needing review.
"""

from functools import partial

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from backend.agents.analysis import analyse
from backend.agents.complaint_client import call_complaint_tool
from backend.agents.follow_up_client import notification_client
from backend.agents.investigation import investigate
from backend.agents.scheduling import ToolError

from .state import ComplaintState


async def send_notice(**arguments):
    async with notification_client() as notify:
        return await notify(**arguments)


async def link_duplicate(state: ComplaintState, *, call=call_complaint_tool, notify=send_notice):
    """Link the complaint to the original one and tell the student. Safe to run again."""
    complaint_id = state["complaint_id"]
    try:
        await call("link_duplicate", complaint_id=complaint_id, duplicate_of=state["duplicate_of"])
    except ToolError:
        # The original was finished or linked itself since investigate ran, so an admin decides.
        return {"duplicate_of": None,
                "review": {"step": "investigate", "reason": "The original complaint can no longer be linked."}}
    # The event ID is the same on a retry, so the student is told only once.
    await notify(event_id=f"duplicate-{complaint_id}-{state['cycle_id']}", complaint_id=complaint_id,
                 recipient_id=state["student_id"], kind="status_update")
    return {"outcome": "duplicate"}


def after_analyse(state):
    return END if state.get("review") else "investigate"


def after_investigate(state):
    return "link_duplicate" if state.get("duplicate_of") and not state.get("review") else END


def build_graph(*, model=None, call=call_complaint_tool, notify=send_notice, load_photo=None):
    retry = RetryPolicy(max_attempts=3)
    builder = StateGraph(ComplaintState)
    builder.add_node("analyse", partial(analyse, model=model, call=call, load_photo=load_photo), retry_policy=retry)
    builder.add_node("investigate", partial(investigate, model=model, call=call), retry_policy=retry)
    builder.add_node("link_duplicate", partial(link_duplicate, call=call, notify=notify), retry_policy=retry)
    builder.add_edge(START, "analyse")
    builder.add_conditional_edges("analyse", after_analyse, ["investigate", END])
    builder.add_conditional_edges("investigate", after_investigate, ["link_duplicate", END])
    builder.add_edge("link_duplicate", END)
    return builder.compile()
