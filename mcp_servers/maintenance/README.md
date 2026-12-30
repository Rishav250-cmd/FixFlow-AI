# Maintenance MCP server

The server reads synthetic complaints and technicians from `data/seed/`. Each
complaint is one job, identified by its existing `complaint_id`. The first three tools
are read-only and need no database. `create_assignment` writes to the shared
PostgreSQL database.

| Tool | Arguments | Result |
| --- | --- | --- |
| `list_maintenance_jobs` | Optional `technician_id` and `status` | Matching complaint records. Omit both filters for all records. No matches returns an empty list. |
| `get_maintenance_job` | `complaint_id` | One complaint record, or an object with an `error` message for an unknown ID. |
| `get_technician_workload` | `technician_id` | The technician ID and `active_jobs` count, or an object with an `error` message for an unknown ID. |

A complaint counts toward workload once when its assigned technician matches and
its status is `assigned` or `in_progress`. A known technician with no active jobs
has a workload of zero. These tools do not see jobs made by `create_assignment` yet.

The four statuses are `registered`, `assigned`, `in_progress` and `resolved`, as in the
database.

## Creating a job

The graph calls this tool after an admin has approved the booking. It needs `DATABASE_URL` in
`.env`. Its name and fields are still to be confirmed by Krishna.

| Tool | Purpose | Arguments | Result |
| --- | --- | --- | --- |
| `create_assignment` | Create the job after a booking is confirmed, and set the complaint to `assigned` | `reservation_id` (text) | `assignment_id`, `reservation_id`, `decided_by` (the admin who approved) and `recipients` (user IDs mapped to email addresses) |

It refuses a reservation that is not `confirmed`. Calling it again with the same reservation
returns the same assignment.

## Run in VS Code

Open a PowerShell terminal in the repository root. On a fresh checkout, set up
Python 3.11+ and the project's pinned packages:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

With that environment ready, run the tests and start the server:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m mcp_servers.maintenance.server
```

Leave the server running. In a second PowerShell terminal with Node.js and npm
available, open MCP Inspector:

```powershell
npx.cmd --yes @modelcontextprotocol/inspector --transport http --server-url http://127.0.0.1:8000/mcp
```

In Inspector, connect using Streamable HTTP, open **Tools**, and list the tools.
With the current seed data, try these calls:

1. Call `list_maintenance_jobs` with `technician_id=T01` and `status=assigned`.
   You should see five complaints. Change the status to `in_progress` to see an empty list.
2. Call `get_maintenance_job` with `complaint_id=CF-1002`. Its status is `resolved`.
3. Call `get_technician_workload` with `technician_id=T01`. The count should be
   five. Try `T15` for zero and `T99` for an unknown technician.

Press Ctrl+C in each terminal when finished. A hosted instance will need the
server module and both seed files in their repository paths. An MCP client can
then use the host's HTTPS endpoint with the same tool names and arguments.
