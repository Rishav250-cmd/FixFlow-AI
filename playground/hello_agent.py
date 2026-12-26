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
SERVER_SCRIPT = Path(__file__).resolve().with_name("hello_server.py")
USER_MESSAGE = "The fan in room 214 is making a loud noise. Check the room and report it."


def readable_content(content: object) -> str:
    """Turn LangChain text blocks into plain text for the terminal."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        text_blocks = [
            block["text"]
            for block in content
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        ]
        if text_blocks:
            return "\n".join(text_blocks)
    return str(content)


def gemini_model() -> ChatGoogleGenerativeAI:
    # Read GOOGLE_API_KEY from the project-root .env file into this process environment.
    load_dotenv(PROJECT_ROOT / ".env")
    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError(
            "Set GOOGLE_API_KEY in the project-root .env file before running this example."
        )
    # Set GEMINI_MODEL to switch models, for example when the default one is overloaded.
    return ChatGoogleGenerativeAI(model=os.getenv("GEMINI_MODEL") or "gemini-3.8-flash")


async def main(model=None) -> None:
    # Tests pass in a scripted model, so they need no API key.
    model = model or gemini_model()

    # The MCP adapter starts hello_server.py as a child process over stdio and discovers its tools.
    # sys.executable makes sure the server uses the same Python environment as this agent.
    mcp_client = MultiServerMCPClient(
        {
            "fixflow_demo": {
                "command": sys.executable,
                "args": [str(SERVER_SCRIPT)],
                "transport": "stdio",
            }
        }
    )
    tools = await mcp_client.get_tools()

    # The adapter turns each discovered MCP tool into a LangChain tool; the ReAct graph
    # gives those tools to Gemini and runs each requested tool call before asking Gemini again.
    agent = create_react_agent(model, tools)

    print(f"User: {USER_MESSAGE}\n")
    final_answer = None

    # Stream graph updates so tool requests and their results are visible as they happen.
    async for update in agent.astream(
        {"messages": [("user", USER_MESSAGE)]},
        # Stop a model that keeps calling tools. Two tool calls in a row need more than 5 steps.
        config={"recursion_limit": 10},
        stream_mode="updates",
    ):
        for node_update in update.values():
            for message in node_update.get("messages", []):
                if isinstance(message, AIMessage):
                    for tool_call in message.tool_calls:
                        print(f"Tool call: {tool_call['name']}")
                        print(f"Arguments: {tool_call['args']}")
                    if not message.tool_calls:
                        final_answer = readable_content(message.content)
                elif isinstance(message, ToolMessage):
                    result = readable_content(message.content)
                    print(f"Tool result ({message.name}): {result}\n")

    print("Final answer:")
    print(final_answer if final_answer is not None else "The agent did not return a final answer.")


if __name__ == "__main__":
    asyncio.run(main())
