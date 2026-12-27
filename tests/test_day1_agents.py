"""Check that each Day 1 LangGraph agent really calls its MCP server.

A scripted model replaces Gemini, so no API key is needed. The MCP servers are real
child processes, and the expected values appear only in their replies.
"""

import io
import unittest
from contextlib import redirect_stdout

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from playground import hello_agent, krishna_agent, soumya_agent


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def scripted_model(*calls):
    """Request each (tool, arguments) pair in its own turn, then finish."""
    messages = [
        AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call-{i}"}])
        for i, (name, args) in enumerate(calls)
    ]
    return ScriptedModel(messages=iter([*messages, AIMessage(content="All done")]))


class TestDay1Agents(unittest.IsolatedAsyncioTestCase):
    async def run_agent(self, agent, *calls):
        output = io.StringIO()
        with redirect_stdout(output):
            await agent.main(scripted_model(*calls))
        return output.getvalue()

    async def test_rishav_hello_agent(self):
        output = await self.run_agent(
            hello_agent,
            ("get_room_info", {"room_number": "214"}),
            ("report_issue", {"room_number": "214", "description": "Loud fan"}),
        )
        self.assertIn("Tool result (get_room_info)", output)
        self.assertIn("Chandrashekhar Azad", output)
        self.assertIn("CF-1001", output)
        self.assertIn("All done", output)

    async def test_krishna_maintenance_agent(self):
        output = await self.run_agent(
            krishna_agent,
            ("get_technician_workload", {"technician_id": "T01"}),
            ("get_maintenance_job", {"complaint_id": "CF-1002"}),
        )
        self.assertIn('"active_jobs": 5', output)
        self.assertIn('"status": "resolved"', output)
        self.assertIn("All done", output)

    async def test_soumya_directory_agent(self):
        output = await self.run_agent(
            soumya_agent,
            ("get_hostel_info", {"building_id": "H02"}),
            ("get_department_info", {"department_id": "D01"}),
        )
        self.assertIn("Chandrashekhar Azad", output)
        self.assertIn("Electrical Maintenance", output)
        self.assertIn("All done", output)


if __name__ == "__main__":
    unittest.main()
