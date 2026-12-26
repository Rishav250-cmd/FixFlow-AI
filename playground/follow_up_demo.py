"""Run one synthetic complaint through the real local Notification MCP server."""

import asyncio
import json
from contextlib import asynccontextmanager

from backend.agents.follow_up import follow_up_node
from backend.agents.follow_up_client import notification_client


async def main():
    case = {
        "complaint_id": "CF-DEMO-5", "status": "in_progress", "cycle_id": "demo-1",
        "remind_at": "2030-01-02T14:00+05:30", "due_at": "2030-01-02T15:00+05:30",
        "reminder_recipient_id": "DEMO-TECH", "escalation_recipient_id": "DEMO-ADMIN",
        "follow_up_events": {},
    }
    guard = asyncio.Lock()

    @asynccontextmanager
    async def open_case(complaint_id):
        async with guard:
            yield case if complaint_id == case["complaint_id"] else None

    async with notification_client() as notify:
        for stamp in ("13:59", "14:00", "14:10", "15:00", "16:00"):
            state = await follow_up_node({"complaint_id": case["complaint_id"]},
                                         open_case=open_case, notify=notify,
                                         now=f"2030-01-02T{stamp}+05:30")
            print(json.dumps(state["follow_up_result"]))


if __name__ == "__main__":
    asyncio.run(main())
