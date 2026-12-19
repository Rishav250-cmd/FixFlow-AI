# FixFlow MCP and LangGraph demo

This folder contains a small MCP server and an agent that uses its tools.

## The pieces

- An **MCP server** is a small program that offers information or actions to an AI app through a shared protocol. Here, `hello_server.py` offers fictional campus room and maintenance data.
- A **tool** is one named function an AI can choose to call. This server has `get_room_info` to look up a room and `report_issue` to register a demo complaint.
- **LangGraph** gives the Gemini model those tools and runs the conversation. The model can ask the MCP client to call a tool, receives its result, and then uses that result to decide what to do next and answer the user.

## Run the demo

From the repository root, create and activate a virtual environment, then install the dependencies:

```bash
python3.14 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Copy the example environment file and add your Google AI Studio API key as the value for `GOOGLE_API_KEY`:

```bash
cp .env.example .env
```

Then run the agent:

```bash
python playground/hello_agent.py
```

The agent starts `hello_server.py` over stdio, loads its tools, asks Gemini to check room 214 and report the fan issue, then prints each tool call and result followed by Gemini's final answer. The room details and complaint registration are fictional; no real maintenance request is sent.
