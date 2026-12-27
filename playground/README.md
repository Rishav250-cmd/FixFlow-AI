# FixFlow MCP and LangGraph demo

This folder contains a small MCP server and one LangGraph agent per team member. Each agent loads tools from a different MCP server through `langchain-mcp-adapters`.

| Agent | MCP server it calls |
| --- | --- |
| `hello_agent.py` (Rishav) | `playground/hello_server.py` |
| `krishna_agent.py` (Krishna) | `mcp_servers/maintenance/server.py` |
| `soumya_agent.py` (Soumya) | `mcp_servers/directory/server.py` |

## The pieces

- An **MCP server** is a small program that offers information or actions to an AI app through a shared protocol. Here, `hello_server.py` offers fictional campus room and maintenance data.
- A **tool** is one named function an AI can choose to call. This server has `get_room_info` to look up a room and `report_issue` to register a demo complaint.
- **LangGraph** gives the Gemini model those tools and runs the conversation. The model can ask the MCP client to call a tool, receives its result, and then uses that result to decide what to do next and answer the user.

## Run the demo

From the repository root, create and activate a virtual environment, then install the dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Copy the example environment file and add your Google AI Studio API key as the value for `GOOGLE_API_KEY`:

```bash
cp .env.example .env
```

Then run any of the agents:

```bash
python playground/hello_agent.py
python playground/krishna_agent.py
python playground/soumya_agent.py
```

If the default Gemini model is overloaded, the agent can hang while it retries. Set another model in `.env`, such as `GEMINI_MODEL=gemini-3.5-flash-lite`.

`hello_agent.py` starts `hello_server.py` over stdio, loads its tools, asks Gemini to check room 214 and report the fan issue, then prints each tool call and result followed by Gemini's final answer. The room details and complaint registration are fictional; no real maintenance request is sent.

## Check without an API key

```bash
python -m unittest tests.test_day1_agents -v
```

A scripted model stands in for Gemini, but the MCP servers and tool calls are real.

## Recorded runs

These were recorded before three names changed: `Hostel B` (H02) is now `Chandrashekhar Azad`, `hostel_id` is now `building_id`, and the status `closed` is now `resolved`.

Run on 26 December 2026 with `GEMINI_MODEL=gemini-3.5-flash-lite`. Excerpts; server logs and some result fields are left out.

`hello_agent.py`:

```text
Tool call: get_room_info
Arguments: {'room_number': '214'}
Tool call: report_issue
Arguments: {'room_number': '214', 'description': 'The fan is making a loud noise.'}
Tool result (report_issue): {"complaint_id": "CF-1001", "status": "registered", ...}
Tool result (get_room_info): {"building": "Hostel B", "floor": 1, "occupant_count": 1}
```

`krishna_agent.py`:

```text
Tool call: get_technician_workload {'technician_id': 'T01'}
Tool call: get_maintenance_job {'complaint_id': 'CF-1002'}
Tool result (get_technician_workload): {"technician_id": "T01", "active_jobs": 5}
Tool result (get_maintenance_job): {"complaint_id": "CF-1002", "status": "closed", ...}
```

`soumya_agent.py`:

```text
Tool call: get_hostel_info {'hostel_id': 'H02'}
Tool call: get_department_info {'department_id': 'D01'}
Tool result (get_hostel_info): {"hostel_id": "H02", "name": "Hostel B", ...}
Tool result (get_department_info): {"department_id": "D01", "name": "Electrical Maintenance", ...}
```
