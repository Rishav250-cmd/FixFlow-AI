"""The one place that connects to the MCP servers. Agents call a tool by its name.

The tools are discovered with langchain-mcp-adapters. A server that is down or not built yet is
skipped, so the others still work, and it is tried again when one of its tools is needed.
"""

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from langchain_core.tools import ToolException
from langchain_mcp_adapters.client import MultiServerMCPClient

from .scheduling import ToolError


log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
WEB_SERVERS = {
    "maintenance": "http://127.0.0.1:8000/mcp",
    "scheduling": "http://127.0.0.1:8001/mcp",
    "notification": "http://127.0.0.1:8002/mcp",
    "complaint": "http://127.0.0.1:8003/mcp",
    "knowledge": None,  # NOT BUILT YET. Set FIXFLOW_KNOWLEDGE_URL when it exists.
}
loaded = {}  # server name -> {tool name: tool}


def connections():
    """How to reach each server. FIXFLOW_<SERVER>_URL replaces the address, as before."""
    # The Campus Directory server has no address. It is started for each call, which takes about 0.2 seconds.
    found = {"directory": {"transport": "stdio", "command": sys.executable,
                           "args": ["-m", "mcp_servers.directory.server"], "cwd": str(ROOT)}}
    for server, address in WEB_SERVERS.items():
        url = os.getenv(f"FIXFLOW_{server.upper()}_URL") or address
        if url:
            found[server] = {"transport": "streamable_http", "url": url}
    return found


async def load_tools():
    """Discover the tools of every server that is not loaded yet. Returns all known tools by name."""
    missing = {server: how for server, how in connections().items() if server not in loaded}
    client = MultiServerMCPClient(missing)

    async def load(server):
        try:
            loaded[server] = {tool.name: tool for tool in await client.get_tools(server_name=server)}
        except Exception:
            log.warning("The %s server is not available, so its tools are missing for now", server)

    await asyncio.gather(*map(load, missing))
    return {name: tool for tools in loaded.values() for name, tool in tools.items()}


async def call_tool(name, **arguments):
    """Return the tool's data. Raise ToolError for a broken rule, ConnectionError for an outage.

    LangGraph's default retry policy retries ConnectionError but not ToolError.
    """
    tool = next((tools[name] for tools in loaded.values() if name in tools), None)
    if tool is None:
        tool = (await load_tools()).get(name)
    if tool is None:
        down = sorted(set(connections()) - set(loaded))
        if down:
            raise ConnectionError(f"The tool {name} was not found. These servers are not available: {', '.join(down)}")
        raise ToolError(f"No MCP server has the tool {name}")

    try:
        content, artifact = await tool.coroutine(**arguments)
    except ToolException as error:
        if "Service unavailable" in str(error):
            raise ConnectionError(str(error)) from error
        raise ToolError(str(error)) from error
    except Exception as error:
        raise ConnectionError(f"The server for {name} could not be reached") from error

    if artifact:
        data = artifact["structured_content"]
        if set(data) == {"result"}:  # FastMCP puts a list inside "result"
            return data["result"]
    else:
        data = json.loads(content[0]["text"])
    if "error" in data:  # how Directory and Maintenance report an unknown ID
        raise ToolError(data["error"])
    return data
