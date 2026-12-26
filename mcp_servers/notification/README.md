# Notification MCP

This local server stores in-app messages and captures simulated emails in SQLite.
It uses the existing Phase 1 Python environment. No email credentials are needed.

## Tools

| Tool | Purpose | Inputs | Output |
| --- | --- | --- | --- |
| `create_in_app_notification` | Put one message in a user's inbox | `event_id`, `recipient_id`, `complaint_id`, `kind` (all text) | `{"notification_id", "status"}`, with status `stored` |
| `send_email_notification` | Simulate one email | The same four, plus `email` (text) | `{"notification_id", "status"}`, with status `simulated` or `failed` |
| `list_in_app_notifications` | Show one user's inbox, newest first | `recipient_id` (text) | A list of inbox messages |

`kind` is `status_update`, `reminder`, `escalation` or `assignment_confirmed`. The server
writes the subject and message itself. Invalid input raises a tool error.

An **inbox message** has these fields:

| Field | Type | Notes |
| --- | --- | --- |
| `notification_id` | whole number | |
| `event_id` | text | The same event never creates a second message |
| `recipient_id` | text | Such as `S01` |
| `complaint_id` | text | Such as `CF-1001` |
| `kind` | text | One of the four kinds above |
| `subject`, `message` | text | |
| `status` | text | `stored` |
| `created_at` | text | UTC without an offset, such as `2027-01-03 04:35:00` |

## Run and try it

From the repository root in VS Code PowerShell:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m mcp_servers.notification.server
```

Leave the server running. In a second PowerShell terminal:

```powershell
npx.cmd --yes @modelcontextprotocol/inspector --transport http --server-url http://127.0.0.1:8002/mcp
```

In Inspector, connect and open **Tools**. Try these calls:

1. Call `create_in_app_notification` with `event_id=status-1`, `recipient_id=S01`,
   `complaint_id=CF-1001` and `kind=status_update`. The result contains a
   `notification_id` and `status=stored`.
2. Call `list_in_app_notifications` with `recipient_id=S01`. The inbox shows the
   subject, message and UTC creation time, newest first.
3. Call `send_email_notification` with the same four arguments as step 1 and
   `email=student@example.test`. The result has `status=simulated`. Repeat the
   call to see the same ID. The fake sender captures one copy in the local
   `fake_mailbox` table. No email provider is contacted.

Use Ctrl+C to stop each terminal. Data persists across restarts in
`data/local-notifications/inbox.sqlite3` (ignored by Git). Set
`FIXFLOW_NOTIFICATION_DB` before starting the server to select another file.

## Contract for the workflow

- The workflow supplies a stable event ID, complaint ID and recipient ID. Both
  delivery tools generate the subject and body from the event kind. Supported
  kinds are `status_update`, `reminder`, `escalation` and `assignment_confirmed`.
- A delivery is unique per event, recipient and channel. Retry with the same
  arguments for the same ID. A changed address, kind or complaint for an existing
  delivery is rejected. A new event uses a new event ID. Check the returned
  status: `failed` allows a retry with the same ID. Invalid input raises a tool error.
- Final assignment notices require `read_confirmed_assignment(event_id)` to
  return a trusted record containing the matching event ID, complaint ID,
  `status="confirmed"`, a nonempty approval ID and approved recipients. The
  proposed `recipients` mapping uses recipient IDs as keys and email addresses
  as values. The email tool checks the destination against this mapping.
  Standalone mode has no approval source, so it refuses these notices.
- Rishav's integration should source assignment events from the approved
  booking, resolve recipient identities from the authenticated workflow, and
  restrict inbox access through the API. The local inbox tool filters by the
  supplied recipient ID. A student-facing API must derive that ID from login.
- A real provider is a later integration. The failed-send test injects a sender
  error and verifies that retry succeeds without creating a second notification.
