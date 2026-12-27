"""Call one tool on the Complaint MCP server."""

import json
import os

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .scheduling import ToolError


async def call_complaint_tool(name, **arguments):
    """Return the tool's data. Raise ToolError for a broken rule, ConnectionError for an outage.

    LangGraph's default retry policy retries ConnectionError but not ToolError.
    """
    url = os.getenv("FIXFLOW_COMPLAINT_URL", "http://127.0.0.1:8003/mcp")
    try:
        async with streamable_http_client(url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments)
    except Exception as error:
        raise ConnectionError("The Complaint server could not be reached") from error

    if result.isError:
        message = " ".join(part.text for part in result.content if part.type == "text")
        if "Service unavailable" in message:
            raise ConnectionError(message)
        raise ToolError(message)
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)
