# Scheduling MCP

Run these commands in VS Code PowerShell from the repository root using the
Phase 1 virtual environment. Scheduling needs the shared PostgreSQL database: set
`DATABASE_URL` in `.env` and load the sample data first, as in the
[main README](../../README.md#getting-started). Its tests also need
`TEST_DATABASE_URL` and are skipped without it.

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
| `status` | text | `held`, `confirmed`, `expired`, `cancelled` or `completed` |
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
4. Call `confirm_appointment` with the reservation ID. No admin has approved this hold,
   so expect a tool error requesting matching admin approval.
5. Call `cancel_reservation` with the same ID. Search again to see the slot
   reappear. An abandoned hold also releases the slot automatically at expiry.

`complete_appointment` needs a confirmed booking, so for this hold it also returns a tool error.

## Demo calendar and integration

- The synthetic shift is daily 09:00–17:00 at UTC+05:30 for technicians marked
  available in the `technicians` table. A busy technician has no slots.
  Search takes the student's free window (up to seven days) and returns
  non-overlapping options of the requested duration, up to eight hours.
- Reservations are stored in the `reservations` table, where the API reads them.
  The agent calls `get_active_reservation(complaint_id)` to recover a live hold
  or a confirmed booking. An empty lookup returns `{"status": "none"}`.
  Each write transaction checks existing bookings before changing the calendar, and the
  database itself also refuses overlapping bookings. A complaint can have one active
  reservation. Holds expire after 15 minutes or at the slot start, whichever
  comes first. A confirmed booking keeps the same reservation ID.
- The Scheduling Agent should pass a routed complaint ID, select a slot within
  the student's window, then give the hold to the approval workflow. The complaint must
  exist in the database.
- `read_admin_approval(reservation_id)` in `server.py` reads the complaint's newest row in
  the `approvals` table, which only the API writes. The approved complaint, technician,
  `start` and `end` must match the hold. A newer proposal that is waiting or rejected
  cancels an older approval. The tool accepts only the reservation ID from its caller.
- On an admin edit, the graph cancels the old hold and holds the chosen slot. An expired
  hold is replaced by a new one for the same approved slot. After confirming, the graph
  uses the reservation ID to create the job and the notifications. For real use,
  replace the synthetic shifts with the agreed roster.
