"""Connect the standalone Scheduling Agent to the three existing MCP services."""

import argparse
import asyncio
import json
from contextlib import asynccontextmanager

from .mcp_client import call_tool
from .scheduling import propose_schedule


@asynccontextmanager
async def scheduling_tools():
    """The tools of the Directory, Maintenance and Scheduling servers, through the shared client."""
    yield call_tool


def scheduling_request(state):
    """Build the agent's request from the shared state in backend/orchestrator/state.py."""
    return {"complaint_id": state["complaint_id"], "department_id": state["routing"]["department_id"],
            "window_start": state["student_window"]["start"], "window_end": state["student_window"]["end"],
            "duration_minutes": state["routing"]["duration_minutes"]}


async def scheduling_node(state, *, connect=scheduling_tools):
    """LangGraph node. Returns only the state fields it changed: scheduling_result and review."""
    async with connect() as call:
        result = await propose_schedule(scheduling_request(state), call)
    review = None
    if result["status"] in ("no_slot", "needs_review"):
        review = {"step": "schedule", "reason": result["reason"]}
    return {"scheduling_result": result, "review": review}


async def propose_once(request):
    async with scheduling_tools() as call:
        return await propose_schedule(request, call)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Propose a repair and temporarily hold its slot.")
    for field in ("complaint_id", "department_id", "window_start", "window_end"):
        parser.add_argument(field)
    parser.add_argument("duration_minutes", type=int)
    request = vars(parser.parse_args())
    print(json.dumps(asyncio.run(propose_once(request)), indent=2))
