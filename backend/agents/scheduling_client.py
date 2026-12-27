"""Connect the standalone Scheduling Agent to the three existing MCP services."""

import argparse
import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from .scheduling import ToolError, propose_schedule


@asynccontextmanager
async def scheduling_tools():
    async with AsyncExitStack() as stack:
        directory = StdioServerParameters(command=sys.executable,
                                          args=["-m", "mcp_servers.directory.server"],
                                          cwd=Path(__file__).resolve().parents[2])
        transports = [
            (stdio_client(directory), ["list_technicians"]),
            (streamable_http_client(os.getenv("FIXFLOW_MAINTENANCE_URL", "http://127.0.0.1:8000/mcp")),
             ["get_technician_workload"]),
            (streamable_http_client(os.getenv("FIXFLOW_SCHEDULING_URL", "http://127.0.0.1:8001/mcp")),
             ["get_active_reservation", "get_available_slots", "reserve_appointment_slot"]),
        ]
        sessions = {}
        for transport, names in transports:
            streams = await stack.enter_async_context(transport)
            session = await stack.enter_async_context(ClientSession(streams[0], streams[1]))
            await session.initialize()
            sessions.update(dict.fromkeys(names, session))

        async def call(name, **arguments):
            result = await sessions[name].call_tool(name, arguments)
            if result.isError:
                raise ToolError(" ".join(part.text for part in result.content if part.type == "text"))
            if result.structuredContent is not None:
                data = result.structuredContent
                return data.get("result", data)
            data = json.loads(result.content[0].text)
            if isinstance(data, dict) and "error" in data:
                raise ToolError(data["error"])
            return data

        yield call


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
