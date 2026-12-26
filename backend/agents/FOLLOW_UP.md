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
  exit. An ordinary unlocked snapshot cannot provide that guarantee. A
  production adapter requires team agreement; the demo implements only an
  in-memory version. If the store is remote, expose an equivalent guarded
  operation through Complaint MCP instead of giving the agent database access.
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

The periodic scan belongs to Phase 6. It can pass candidate complaint IDs to
this node, which checks each current record again before dispatch.
