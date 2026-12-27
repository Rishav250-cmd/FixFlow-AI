# Scheduling MCP

Run these commands in VS Code PowerShell from the repository root using the
Phase 1 virtual environment. Scheduling uses Python's built-in SQLite library.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m mcp_servers.scheduling.server
```

In a second terminal, start Inspector:

```powershell
npx.cmd --yes @modelcontextprotocol/inspector --transport http --server-url http://127.0.0.1:8001/mcp
```

Connect, open **Tools**, then list the tools. Scheduling uses port 8001 so
Maintenance can use port 8000 at the same time.

## Tools

| Tool | Purpose | Inputs | Output |
| --- | --- | --- | --- |
| `get_active_reservation` | Find a complaint's live hold or confirmed booking, for example on a retry | `complaint_id` (text) | A reservation, or `{"status": "none"}` |
| `get_available_slots` | List a technician's free slots in the student's window | `technician_id` (text), `window_start`, `window_end` (time), `duration_minutes` (whole number, 1 to 480) | A list of `{"start", "end"}`. Empty if the technician is busy or nothing is free. |
| `reserve_appointment_slot` | Hold one slot for up to 15 minutes | `complaint_id`, `technician_id` (text), `start`, `end` (time) | A reservation with status `held` |
| `confirm_appointment` | Confirm a live hold that an admin has approved | `reservation_id` (text) | A reservation with status `confirmed` |
| `cancel_reservation` | Release a hold. Confirmed and completed bookings cannot be cancelled. | `reservation_id` (text) | A reservation with status `cancelled` |
| `complete_appointment` | Close a confirmed booking when the job is done. Repeating it is harmless. | `reservation_id` (text) | A reservation with status `completed` |

A **time** is ISO 8601 text in whole minutes with an offset, such as
`2027-01-04T14:00+05:30`. Invalid input or a broken rule raises a tool error.

A **reservation** has these fields:

| Field | Type | Notes |
| --- | --- | --- |
| `reservation_id` | text | UUID |
| `complaint_id` | text | Such as `CF-1001` |
| `technician_id` | text | Such as `T01` |
| `status` | text | `held`, `confirmed`, `cancelled` or `completed` |
| `start`, `end` | time | Campus time, `+05:30` |
| `expires_at` | time | Only present while the status is `held` |

A `completed` booking is no longer active: `get_active_reservation` returns `{"status": "none"}`,
so a reopened complaint can get a new booking, and any time left in the slot is free again.

## Try a reservation

Pick a future date. In the examples below, replace `YYYY-MM-DD` with that date.
Use whole-minute ISO timestamps with an explicit UTC offset for each tool.

1. Call `get_available_slots` with `technician_id=T01`,
   `window_start=YYYY-MM-DDT14:00+05:30`, `window_end=YYYY-MM-DDT15:00+05:30`
   and `duration_minutes=30`. A fresh calendar offers two half-hour slots.
2. Call `reserve_appointment_slot` with `complaint_id=CF-1001`,
   `technician_id=T01` and the `start` and `end` copied from the first slot.
   Save the returned `reservation_id`. An identical retry returns the same ID.
3. Try reserving an overlapping slot for the same technician and a different
   complaint. Inspector shows a conflict. An appointment that starts exactly
   when another ends is allowed.
4. Call `confirm_appointment` with the reservation ID. In the standalone server,
   expect a tool error requesting matching admin approval.
5. Call `cancel_reservation` with the same ID. Search again to see the slot
   reappear. An abandoned hold also releases the slot automatically at expiry.

`complete_appointment` needs a confirmed booking, so in the standalone server it also returns a
tool error. The tests confirm a booking with a made-up approval first.

## Demo calendar and integration

- The synthetic shift is daily 09:00–17:00 at UTC+05:30 for technicians marked
  available in the existing technician seed. A busy technician has no slots.
  Search takes the student's free window (up to seven days) and returns
  non-overlapping options of the requested duration, up to eight hours.
- Reservations persist across restarts in `data/local-scheduling/calendar.sqlite3`.
  The agent calls `get_active_reservation(complaint_id)` to recover a live hold
  or a confirmed booking. An empty lookup returns `{"status": "none"}`.
  Set `FIXFLOW_SCHEDULING_DB` to use another file. Each write transaction checks
  existing bookings before changing the calendar. A complaint can have one active
  reservation. Holds expire after 15 minutes or at the slot start, whichever
  comes first. A confirmed booking keeps the same reservation ID.
- The Scheduling Agent should pass a routed complaint ID, select a slot within
  the student's window, then give the hold to the approval workflow. The local
  calendar treats complaint IDs as references supplied by that workflow.
- Rishav's integration point is `read_admin_approval(reservation_id)` in
  `server.py`. The proposed trusted record contains `approval_id`,
  `decision="approved"`, and the exact `reservation_id`, `complaint_id`,
  `technician_id`, `start` and `end` from the hold. The tool accepts only the
  reservation ID from its caller. Tests supply approval records in memory.
- On an admin edit, cancel the old hold and request a new one. An expired hold
  also requires a new reservation and approval. After confirming, the
  orchestrator can use the reservation ID when creating the job and notifications.
  For hosted integration, connect the team approval store and persistent
  shared calendar, and replace the synthetic shifts with the agreed roster.
