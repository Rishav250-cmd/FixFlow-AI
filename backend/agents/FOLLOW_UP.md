# Follow-up Agent

One call checks one complaint. The workflow supplies the deadline, optional
reminder time and recipients. For example, a repair with a 14:00 reminder and
a 15:00 deadline produces these results:

| Current state | Result |
| --- | --- |
| Open at 13:59 | No action |
| Open at 14:00 | One reminder in the designated recipient's inbox |
| Open at 15:00 or later | One escalation in the designated recipient's inbox |
| Resolved or closed | No action, including after the deadline |
| Missing deadline or unknown status | Needs review |

Open statuses are `registered`, `assigned` and `in_progress`. A missing reminder
time disables reminders. All times require a timezone offset. A late first
check goes straight to escalation. The agent records a follow-up event without
changing the underlying repair status.

## Run in VS Code

From the repository root in a PowerShell terminal:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m mcp_servers.notification.server
```

With the server running, open another PowerShell terminal in the same folder:

```powershell
.\.venv\Scripts\python.exe -m playground.follow_up_demo
```

The five synthetic checks print `no_action`, `reminder`, `no_action`,
`escalation` and `no_action`. The demo keeps complaint history in memory and
writes two in-app messages to the local Notification MCP inbox
for `DEMO-TECH` and `DEMO-ADMIN`. Replaying the demo uses the same IDs. Use
`FIXFLOW_NOTIFICATION_DB` on the server for a separate inbox file, or
`FIXFLOW_NOTIFICATION_URL` on the client for a different MCP endpoint.

## Handoff to the complaint workflow

The node in `follow_up.py` reads `state["complaint_id"]` and returns a partial
update under `follow_up_result`. Bind the following dependencies when registering it:

- `open_case(complaint_id)` is an async context manager supplied by the
  authoritative complaint store. It yields the **current** record or `None`.
  It must serialize checks with resolution, reopening and deadline edits for
  that complaint, and persist changes to `follow_up_events` on successful
  exit. An ordinary unlocked snapshot cannot provide that guarantee. For real
  complaints, `ComplaintCases` in `backend/jobs/complaint_cases.py` does this
  with the Complaint tools `claim_follow_up` and `save_follow_up`.
- The record contains `complaint_id`, `status`, `cycle_id`, `due_at`, optional
  `remind_at`, `reminder_recipient_id`, `escalation_recipient_id` and a
  `follow_up_events` dictionary keyed by event ID. The case owner supplies
  policy and recipient IDs. Keep each action's recipient stable within its cycle,
  including retries. Use a new cycle ID on reopening or deliberate policy reset.
- `notify(**arguments)` calls Phase 3's `create_in_app_notification`. The
  `notification_client()` context manager in `follow_up_client.py` supplies
  that callable. The optional `now` argument supports tests and the demo.
- A stored receipt adds the notification ID, event kind, recipient, cycle
  and check time to the audit history. Transport and storage failures propagate
  so the caller can retry. If delivery succeeded but its receipt or the case
  commit was lost, the next attempt uses the same event ID. Notification MCP
  returns its existing delivery for that event, recipient and channel.

## Background job

`backend/jobs/follow_up.py` lists candidate IDs and calls the agent once per
case. The source reopens the current case under a guard before the agent
decides. Each scan opens a fresh Notification MCP session. A failed case is
logged and the scan continues. The next scan retries outstanding work.

### Run it with real complaints

Set `DATABASE_URL` in `.env` and start the Complaint and Notification MCP servers. Then run:

```powershell
.\.venv\Scripts\python.exe -m backend.jobs.follow_up
```

It checks every 60 seconds, or as set with `--interval-seconds`. Add `--once` for a single scan.
Only open complaints with a deadline are checked. Linked duplicates are left out. The graph saves
the deadline after a booking.

The worker claims each complaint before the check and saves what was sent afterwards. A second
worker waits for the claim, then sees that the message was sent. If a worker stops in between, the
claim ends within 60 seconds. The next check uses the same event ID, so nobody is told twice.

### Try two scans on your laptop

Start the Notification MCP server in one PowerShell terminal as shown above.
In another terminal at the repository root, run:

```powershell
.\.venv\Scripts\python.exe -m backend.jobs.follow_up --demo --once
.\.venv\Scripts\python.exe -m backend.jobs.follow_up --demo --once
```

On first use, the demo seeds an assigned complaint due in five minutes, an
already overdue complaint, and a resolved one. The first scan records one
reminder for `WORKER-TECH` and one escalation for `WORKER-ADMIN`. An immediate
second scan reports two `no_action` results. After five minutes the first
complaint is eligible for its own escalation. Its earlier reminder is retained.
Subsequent launches keep the original deadlines and receipts.

For continuous polling, run:

```powershell
.\.venv\Scripts\python.exe -m backend.jobs.follow_up --demo --interval-seconds 60
```

The first scan starts immediately. The worker waits the specified interval
after each completed scan. Stop it with Ctrl+C. A one-shot scan exits with a
nonzero status on infrastructure or delivery failure. A periodic worker logs
scan failures and reconnects on the next pass.

The synthetic case store is `data/local-follow-up/cases.sqlite3`. The inbox
is in the separate Phase 3 database. For an isolated run, set
`FIXFLOW_FOLLOW_UP_DB` on the worker and `FIXFLOW_NOTIFICATION_DB` on the server
to fresh file paths. The demo uses SQLite transactions to serialize overlapping
checks, including across processes. A successful delivery with a lost receipt
can be retried using the same Phase 5 event ID.

### Deployment

Run the job in a dedicated worker process, or schedule a one-shot invocation.
Set `DATABASE_URL`, `FIXFLOW_COMPLAINT_URL` and `FIXFLOW_NOTIFICATION_URL` for
it. The demo store is for local verification only.
