import json
import os
from contextlib import asynccontextmanager

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@asynccontextmanager
async def notification_client():
    """Connect the follow-up node to the single in-app tool it needs."""
    url = os.getenv("FIXFLOW_NOTIFICATION_URL", "http://127.0.0.1:8002/mcp")
    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()

            async def notify(**arguments):
                reply = await session.call_tool("create_in_app_notification", arguments)
                if reply.isError:
                    raise RuntimeError(" ".join(part.text for part in reply.content if part.type == "text"))
                if reply.structuredContent is not None:
                    return reply.structuredContent
                return json.loads(reply.content[0].text)

            yield notify
