# Campus Directory MCP server

Answers questions about hostels, departments and technicians. All six tools are read-only and
read the JSON files in [data/seed/](../../data/seed/README.md), so the server needs no database
or API key.

## Tools

All inputs are text. Capital and small letters are treated the same, so `h02` finds `H02`.

| Tool | Purpose | Input | Output |
| --- | --- | --- | --- |
| `list_hostels` | List every hostel | None | A list of hostels |
| `get_hostel_info` | Look up one hostel | `building_id`, such as `H02` | One hostel |
| `list_departments` | List every department | None | A list of departments |
| `get_department_info` | Look up one department | `department_id`, such as `D01` | One department |
| `list_technicians` | List technicians | Optional `department_id` | A list of technicians. Without a department, all of them. |
| `get_technician_info` | Look up one technician | `technician_id`, such as `T01` | One technician |

### What each record contains

| Record | Fields |
| --- | --- |
| Hostel | `building_id`, `name`, `type` (`boys` or `girls`), `rooms`, `floors`, `room_style` (`numeric` or `alphanumeric`), `capacity`, `occupied`, `department` |
| Department | `department_id`, `name`, `category` |
| Technician | `technician_id`, `name`, `department_id`, `specialization`, `availability` (`available` or `busy`) |

A hostel's `department` is a department **name**, not an ID.

### If nothing is found

The three `get_` tools return an object with an `error` message:

```json
{"error": "No hostel found with ID H99"}
```

`list_technicians` returns an empty list for an unknown department.

## Run

Run this from the repository root:

```bash
python -m mcp_servers.directory.server
```

The server uses **stdio**, not a web address, so it waits silently for a client. You normally do
not start it yourself: the agent that needs it does. For an example with
`langchain-mcp-adapters`, see [soumya_agent.py](../../playground/soumya_agent.py).

To try the tools by hand, use MCP Inspector:

```bash
npx --yes @modelcontextprotocol/inspector python -m mcp_servers.directory.server
```

## Test

```bash
python -m unittest tests.test_directory -v
```
