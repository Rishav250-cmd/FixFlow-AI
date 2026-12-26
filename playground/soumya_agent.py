"""Soumya's Day 1 agent: LangGraph calling the Campus Directory MCP server.

Run from the repository root: python playground/soumya_agent.py
"""

import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent


PROJECT_ROOT = Path(__file__).resolve().parents[1]
USER_MESSAGE = "What is hostel H02 called, and what is the name of department D01?"


def gemini_model() -> ChatGoogleGenerativeAI:
    load_dotenv(PROJECT_ROOT / ".env")
    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError("Set GOOGLE_API_KEY in the project-root .env file first.")
    return ChatGoogleGenerativeAI(model=os.getenv("GEMINI_MODEL") or "gemini-3.8-flash")


async def main(model=None) -> None:
    # Tests pass in a scripted model, so they need no API key.
    model = model or gemini_model()

    # Start the Campus Directory server as a child process and discover its tools over MCP.
    client = MultiServerMCPClient(
        {
            "directory": {
                "command": sys.executable,
                "args": ["-m", "mcp_servers.directory.server"],
                "cwd": str(PROJECT_ROOT),
                "transport": "stdio",
            }
        }
    )
    tools = await client.get_tools()
    print("Tools loaded over MCP:", ", ".join(tool.name for tool in tools))

    # The graph loops: the model picks a tool, LangGraph runs it, the model reads the result.
    agent = create_react_agent(model, tools)
    print(f"User: {USER_MESSAGE}\n")
    result = await agent.ainvoke(
        {"messages": [("user", USER_MESSAGE)]},
        config={"recursion_limit": 10},
    )

    # A ToolMessage exists only when the graph really ran a tool.
    for message in result["messages"]:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                print(f"Tool call: {call['name']} {call['args']}")
        elif isinstance(message, ToolMessage):
            print(f"Tool result ({message.name}): {message.text}\n")
    print("Final answer:")
    print(result["messages"][-1].text)


if __name__ == "__main__":
    asyncio.run(main())
