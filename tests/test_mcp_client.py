"""Test the shared MCP client with real servers on free ports. No key or database is needed."""

import asyncio
import logging
import os
import socket
import sys
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

import uvicorn
from mcp.server.fastmcp import FastMCP

from backend.agents import mcp_client
from backend.agents.mcp_client import call_tool, load_tools
from backend.agents.scheduling import ToolError
from mcp_servers.directory.server import list_departments


# Nothing listens on port 1, so every server with an address is down.
NO_SERVERS = {f"FIXFLOW_{name.upper()}_URL": "http://127.0.0.1:1/mcp"
              for name in ("maintenance", "scheduling", "notification", "complaint")}


@asynccontextmanager
async def running(server):
    """Run a FastMCP server on a free port, give its address and really stop it at the end."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        web = uvicorn.Server(uvicorn.Config(server.streamable_http_app(), log_level="critical"))
        task = asyncio.create_task(web.serve(sockets=[listener]))
        while not web.started and not task.done():
            await asyncio.sleep(0.05)
        try:
            yield f"http://127.0.0.1:{listener.getsockname()[1]}/mcp"
        finally:
            web.should_exit = True
            await task


def example_server():
    server = FastMCP("Example", log_level="ERROR")

    @server.tool()
    def one_row(row_id: str) -> dict:
        return {"error": f"No row {row_id}"} if row_id == "none" else {"row_id": row_id}

    @server.tool()
    def typed_row() -> dict[str, int]:
        return {"count": 3}

    @server.tool()
    def rows(count: int) -> list[dict]:
        return [{"row": number} for number in range(count)]

    @server.tool()
    def refuse(reason: str) -> dict:
        raise ValueError(reason)

    return server


class TestMcpClient(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.enterContext(patch.dict(os.environ, NO_SERVERS))
        os.environ.pop("FIXFLOW_KNOWLEDGE_URL", None)
        self.enterContext(patch.dict(mcp_client.loaded, clear=True))

    async def test_servers_that_are_down_or_not_built_do_not_crash_it(self):
        self.assertNotIn("knowledge", mcp_client.connections())
        tools = await load_tools()
        self.assertEqual(set(mcp_client.loaded), {"directory"})
        self.assertIn("list_departments", tools)
        self.assertEqual(await call_tool("list_departments"), list_departments())
        with self.assertRaisesRegex(ConnectionError, "complaint, maintenance, notification, scheduling"):
            await call_tool("get_complaint", complaint_id="CF-1001")

    async def test_a_server_that_starts_later_is_found(self):
        with self.assertRaises(ConnectionError):
            await call_tool("one_row", row_id="1")
        async with running(example_server()) as url:
            os.environ["FIXFLOW_KNOWLEDGE_URL"] = url
            self.assertEqual(await call_tool("one_row", row_id="1"), {"row_id": "1"})
        with self.assertRaises(ConnectionError):  # it is known now, but it stopped
            await call_tool("one_row", row_id="1")

    async def test_results_and_errors(self):
        async with running(example_server()) as url:
            os.environ["FIXFLOW_COMPLAINT_URL"] = url
            self.assertEqual(await call_tool("typed_row"), {"count": 3})
            for count in (0, 1, 3):
                self.assertEqual(await call_tool("rows", count=count), [{"row": number} for number in range(count)])
            with self.assertRaisesRegex(ToolError, "No row none"):
                await call_tool("one_row", row_id="none")
            with self.assertRaisesRegex(ToolError, "Slot overlaps$"):  # the Scheduling agent reads the ending
                await call_tool("refuse", reason="Slot overlaps")
            with self.assertRaisesRegex(ConnectionError, "database"):
                await call_tool("refuse", reason="Service unavailable: database")
            with self.assertRaises(ToolError):
                await call_tool("rows", count="many")

    async def test_an_unknown_tool_is_not_retried_when_every_server_answers(self):
        directory = {"directory": mcp_client.connections()["directory"]}
        with patch.object(mcp_client, "connections", lambda: directory), self.assertRaises(ToolError):
            await call_tool("no_such_tool")

    async def test_a_broken_program_is_an_outage(self):
        with patch.object(sys, "executable", "/no/such/program"), self.assertRaises(ConnectionError):
            await call_tool("list_departments")


if __name__ == "__main__":
    unittest.main()
