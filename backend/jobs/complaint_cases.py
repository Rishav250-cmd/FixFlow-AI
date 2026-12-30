"""The real complaints for the follow-up worker. playground/follow_up_cases.py is the demo version."""

import asyncio
from contextlib import asynccontextmanager

from backend.agents.mcp_client import call_tool
from backend.agents.scheduling import ToolError
from mcp_servers.complaint.store import database


def open_complaints():
    """Unfinished complaints with a deadline, the most urgent first. Linked duplicates follow their original."""
    with database() as db:
        rows = db.execute("SELECT complaint_id FROM complaints WHERE status <> 'resolved' AND duplicate_of IS NULL "
                          "AND due_at IS NOT NULL ORDER BY due_at, complaint_id").fetchall()
    return [row["complaint_id"] for row in rows]


class ComplaintCases:
    def __init__(self, *, call=call_tool, wait_seconds=0.5):
        self.call, self.wait_seconds = call, wait_seconds

    async def candidate_ids(self):
        return await asyncio.to_thread(open_complaints)

    async def claim(self, complaint_id):
        """Wait while another worker checks this complaint. The worker's own time limit ends a long wait."""
        while True:
            try:
                return await self.call("claim_follow_up", complaint_id=complaint_id)
            except ToolError as error:
                if "Busy:" not in str(error):
                    raise
            await asyncio.sleep(self.wait_seconds)

    @asynccontextmanager
    async def open_case(self, complaint_id):
        """The claim stops status changes until the check is saved.

        After an error nothing is saved, and the claim ends by itself within 60 seconds. The next check
        uses the same event ID, so a message that was already delivered is not sent again.
        """
        case = await self.claim(complaint_id)
        before = set(case["follow_up_events"])
        yield case
        if case["follow_up_claim_id"]:  # None if the complaint was resolved after it was listed
            new = {key: event for key, event in case["follow_up_events"].items() if key not in before}
            await self.call("save_follow_up", complaint_id=complaint_id,
                            follow_up_claim_id=case["follow_up_claim_id"], follow_up_events=new)
