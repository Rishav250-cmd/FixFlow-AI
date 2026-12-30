# Backend handoff for LangGraph

This guide covers the Maintenance, Scheduling and Notification MCP servers,
the Scheduling and Follow-up agents, and the periodic follow-up worker.
The local checks use synthetic data. The main graph and the approval endpoint
now use these servers, so the steps under "Scheduling and admin approval" are
built. See [graph-design.md](graph-design.md) and
[backend/api](../backend/api/README.md). The follow-up worker uses the Complaint
MCP server and runs outside the graph.

## Start the services

From the repository root, run each command in its own VS Code PowerShell
terminal using Python 3.11+ and the project's pinned MCP SDK:

| Service | Start command | Local Streamable HTTP endpoint |
| --- | --- | --- |
| Maintenance | `.\.venv\Scripts\python.exe -m mcp_servers.maintenance.server` | `http://127.0.0.1:8000/mcp` |
| Scheduling | `.\.venv\Scripts\python.exe -m mcp_servers.scheduling.server` | `http://127.0.0.1:8001/mcp` |
| Notification | `.\.venv\Scripts\python.exe -m mcp_servers.notification.server` | `http://127.0.0.1:8002/mcp` |

The standalone Scheduling client starts Campus Directory over stdio with
`python -m mcp_servers.directory.server`. It supports
`FIXFLOW_MAINTENANCE_URL` and `FIXFLOW_SCHEDULING_URL`. The Follow-up client
supports `FIXFLOW_NOTIFICATION_URL`. Set endpoints on the client or worker.
All three servers read `DATABASE_URL` from `.env`. The notification inbox is
still a SQLite file, set with `FIXFLOW_NOTIFICATION_DB`. For a shared deployment,
configure authenticated service access and durable storage before connecting
live campus data.

## Scheduling and admin approval

1. **After Routing**, the node reads `complaint_id`, `student_window`
   (`start`, `end`) and `routing` (`department_id` and integer
   `duration_minutes`) from the shared state. Supply ISO
   timestamps with explicit offsets. The node supports windows up to seven
   days and durations from 1 to 480 minutes.
2. Register the async `backend.agents.scheduling_client.scheduling_node`,
   or call `propose_schedule(request, call)` with the graph's MCP client.
   The agent uses Directory's `list_technicians`, Maintenance's
   `get_technician_workload` and Scheduling's `get_active_reservation`,
   `get_available_slots` and `reserve_appointment_slot`. The adapter should
   decode structured MCP results or JSON text and raise the agent's
   `ToolError` for tool errors. In particular, preserve the Scheduling
   conflict message so the agent can try the next option.
3. Read the partial update `state["scheduling_result"]`. For
   `awaiting_approval`, checkpoint the exact reservation ID, complaint,
   technician, start, end and expiry. Put the human pause in the next
   graph node and resume the same graph thread. Route `no_slot` to a new
   student window or manual scheduling. Route `needs_review` to admin
   review of the existing hold. For `already_confirmed`, reconcile the
   existing appointment and downstream effects using its reservation ID.
4. On approval, the authenticated admin endpoint saves the decision in the
   `approvals` table. Scheduling's `read_admin_approval(reservation_id)`
   reads it there and returns `approval_id`, `decision="approved"`, `reservation_id`, `complaint_id`,
   `technician_id`, `start` and `end`. Then the graph calls
   `confirm_appointment(reservation_id)`. The approval is for a complaint,
   technician and time, not for one hold. After an edit, or when the hold has
   expired, the graph holds the approved slot again and confirms it. If the
   slot is taken, the admin gets a new proposal. A rejection cancels the hold.
5. After confirmation, Maintenance's `create_assignment(reservation_id)` saves
   the job. A repeat returns the same job. The event ID is
   `assigned-<reservation_id>`. Notification's
   `read_confirmed_assignment(event_id)` finds the job in PostgreSQL and returns
   `event_id`, `complaint_id`, `status="confirmed"`, `approval_id` and
   `recipients` (recipient IDs mapped to their email addresses). The graph sends
   `kind="assignment_confirmed"` with the same event ID on retries.
   This lets a resumed run recover from a failure after booking without
   creating a second booking, assignment or notification.

## Follow-up agent and worker

- For one complaint, call `backend.agents.follow_up.follow_up_node` with
  `state["complaint_id"]` and bind `open_case` and `notify`. The node
  returns `follow_up_result` with the action, reason and, when recorded,
  a delivery event. The existing client calls Notification's
  `create_in_app_notification`.
- `ComplaintCases` in `backend/jobs/complaint_cases.py` is the source for real
  complaints. Any source needs async `candidate_ids()` and
  `open_case(complaint_id)`, an async context manager. It must load the
  current case, serialize checks with status or deadline changes, and save
  `follow_up_events` on successful exit. A plain list or stale MCP snapshot
  does not provide this guarantee. The real source uses the Complaint tools
  `claim_follow_up` and `save_follow_up`.
- Supply `status`, `cycle_id`, `due_at`, optional `remind_at`, and the
  reminder and escalation recipient IDs. Keep recipient IDs stable within
  a cycle, use a new cycle on reopening, and persist delivery receipts.
  The stable event ID allows retries if delivery succeeded before the
  complaint receipt was saved.
- Run `backend.jobs.follow_up.run_periodically(source, interval_seconds)`
  in a dedicated worker, or schedule `scan_once(source)` externally.
  The CLI checks real complaints. With `--demo` it uses synthetic SQLite cases.
  Choose the real deadlines, recipients and worker interval with the team.

## Verification before the pull request

These are the results from before the graph was connected.

Run the suite from the repository root in VS Code PowerShell:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

- **60 tests passed** on Python 3.14.7 with MCP SDK 1.30.0. The installed
  MCP environment passed the dependency check. The suite also passed
  after installing all pins from `requirements.txt` in a temporary environment.
- **All 11 tools were discoverable in MCP Inspector** across the three HTTP
  servers. Live calls verified job lookup and workload, scheduling holds
  and conflicts, and inbox and simulated email behavior.
- **The live Scheduling Agent** proposed a hold and recovered the same
  reservation on retry. The server refused confirmation without matching
  approval. Unit tests verified confirmation with a simulated trusted record.
- **The live Follow-up Agent and worker** ran against Notification MCP using
  temporary databases. Repeated demo runs, overlapping workers and a worker
  restart produced one row per expected reminder or escalation. The
  resolved complaint received none. The email check wrote only to the
  fake mailbox.
- **LangGraph 1.3.5** invoked both async nodes in separate single-node test
  graphs with stand-in tool and complaint sources. The scheduling node
  returned `scheduling_result.status="no_slot"`. The follow-up node
  returned `follow_up_result.action="no_action"` for a resolved complaint.

`tests/test_approvals.py` now checks approval, edit, rejection, expired holds and
interrupted runs, without duplicate assignments or notices. Still to test:
resolving a live complaint prevents a later worker dispatch, hosted service
startup and real email.
