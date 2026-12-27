# Scheduling Agent

The agent takes a routed complaint and a student's free window. Directory
provides department technicians, Maintenance counts their active jobs, and
Scheduling provides free slots and creates a temporary hold. These MCP calls
use the project's Python SDK. The comparisons are deterministic and require no
model credentials. The agent has no confirmation or notification tool.

## Run in VS Code

Open three PowerShell terminals at the repository root. In the first two, start
Maintenance and Scheduling respectively using the existing virtual environment:

```powershell
.\.venv\Scripts\python.exe -m mcp_servers.maintenance.server
```

```powershell
.\.venv\Scripts\python.exe -m mcp_servers.scheduling.server
```

In the third terminal, run a synthetic complaint through the agent:

```powershell
$day = (Get-Date).AddDays(1).ToString("yyyy-MM-dd")
.\.venv\Scripts\python.exe -m backend.agents.scheduling_client CF-1001 D01 "${day}T14:00+05:30" "${day}T15:00+05:30" 30
```

The client starts Directory over stdio and connects to the HTTP servers on
ports 8000 and 8001. Set `FIXFLOW_MAINTENANCE_URL` or `FIXFLOW_SCHEDULING_URL`
to use different MCP endpoints. A successful demo **writes a temporary hold**
to the Scheduling calendar. Repeating the command recovers the same live hold.
It expires after at most 15 minutes, or you can release it with Scheduling's
`cancel_reservation` tool. The unit tests use a temporary calendar:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Handoff to the main graph

The async node is `scheduling_node(state)` in `scheduling_client.py`. The main graph runs it
after Routing. The MCP calls go through the shared client in `mcp_client.py`. You can also
call `propose_schedule(request, call)` with another client.
That callable takes a tool name and keyword arguments, returns the decoded tool
data and raises `ToolError` for MCP tool errors. Transport errors propagate so
the graph can retry or alert an admin.

The node reads these fields of the shared state, described in
[docs/graph-design.md](../../docs/graph-design.md), section 4:

```json
{"complaint_id": "CF-1001",
 "routing": {"department_id": "D01", "duration_minutes": 30},
 "student_window": {"start": "2030-01-02T14:00+05:30", "end": "2030-01-02T15:00+05:30"}}
```

Supply whole-minute timestamps with offsets, a positive window of up to seven
days and a duration of 1–480 minutes. Priority is upstream routing information;
this node schedules one complaint at a time. Among available technicians with
suitable slots, it sorts by fewest active jobs, earliest start, then technician ID.
If a competing request takes a slot, the agent tries the next ranked option.

The node returns `scheduling_result`, containing `complaint_id`, `department_id`, `status`,
`reason` and `reservation`. It also returns `review`: the step and reason for `no_slot` and
`needs_review`, so the graph can go to `admin_review`, and `null` for the other two.

| Status | Graph action |
| --- | --- |
| `awaiting_approval` | Present the held technician, start, end, reservation ID and expiry to the admin. On approval, validate that exact live hold through Scheduling. Re-propose and obtain fresh approval if it expired. |
| `no_slot` | Ask for another student window or send to manual scheduling. The reservation is null. |
| `needs_review` | A live hold exists but no longer matches the request. Let an admin decide whether to release it and rerun. |
| `already_confirmed` | A prior execution already booked this complaint. Reconcile the graph state using the existing reservation ID. |

Admin approval, confirmation, assignment writes and notifications belong to the
main workflow. Its approval service remains a team integration point.
