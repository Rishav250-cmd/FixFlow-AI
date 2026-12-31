# API contract

This is the agreement between the React frontend and the FastAPI backend. Built so far:
`POST /auth/login`, `GET /auth/me`, `GET /buildings`, `POST /complaints`, `GET /complaints`,
`GET /complaints/{complaint_id}`, `PATCH /complaints/{complaint_id}/status`,
`POST /complaints/{complaint_id}/photos`, `GET /approvals`, `POST /approvals/{approval_id}/decision`,
`GET /technicians` and `GET /technicians/{technician_id}/slots`,
see [backend/api](../backend/api/README.md). The rest is still a design. Field names match
[graph-design.md](graph-design.md) and [database.sql](database.sql).

## 1. Basics

- **Base URL:** `http://localhost:8080/api/v1`. Port 8000 is taken by the Maintenance server.
- **Format:** JSON, except the two endpoints that upload photos.
- **Login:** send `Authorization: Bearer <access_token>` on every request except
  `POST /auth/login` and `GET /health`.
- **Times:** ISO 8601 with an offset, such as `2027-01-04T14:00:00+05:30`.
- **Lists:** add `?page=1&page_size=20` (at most 100). Every list that uses pages returns
  `{"items": [...], "page": 1, "page_size": 20, "total": 57}`.
- **Empty values:** a field with no value is sent as `null`, never left out.

### Who can do what

| | Student | Technician | Admin |
| --- | --- | --- | --- |
| Complaints they can see | Only their own | Only those assigned to them | All |
| Create, give feedback, reopen | Own | No | No |
| Change status | No | Own jobs | No |
| Approvals, audit log, dashboard | No | No | Yes |

**How this is enforced:** the user ID comes from the signed token, never from the request, and the
role comes from the database, so a disabled account loses access at once.
Each complaint query includes the owner, such as `WHERE complaint_id = ... AND student_id =
...`. Asking for someone else's complaint returns `404`, not `403`, so nobody can find out
which IDs exist.

### Statuses

`status` has four values: `registered`, `assigned`, `in_progress`, `resolved`.

| From | To | Caused by |
| --- | --- | --- |
| `registered` | `assigned` | The graph, after an admin approves |
| `assigned` | `in_progress` | The technician |
| `in_progress` | `resolved` | The technician |
| `registered` | `resolved` | An admin rejects the complaint, or the original of a linked duplicate is resolved |
| `resolved` | `registered` | The student reopens it |

Two other fields give more detail without adding statuses:

- **`resolution`:** `repaired` or `rejected`, set only when the status is `resolved`. The
  frontend should show "Rejected" when it is `rejected`.
- **`workflow_stage`:** where the graph is. One of `analysing`, `investigating`, `routing`,
  `scheduling`, `awaiting_approval`, `needs_admin_review`, `confirming`, `done`, `failed`.
  It is `null` for old seed complaints.

### Errors

Every error has the same shape. FastAPI's own validation errors must be converted to it.

```json
{"error": {"code": "invalid_input", "message": "Please describe the problem.", "fields": {"description": "Required"}}}
```

`fields` is `null` unless the code is `invalid_input`.

| HTTP | `code` | Meaning |
| --- | --- | --- |
| 401 | `wrong_login` | Wrong email or password. The message does not say which. |
| 401 | `not_logged_in` | The token is missing, wrong or expired |
| 403 | `not_allowed` | This role cannot use this endpoint |
| 404 | `not_found` | It does not exist, or this user may not see it |
| 409 | `wrong_state` | Not possible right now, such as resolving a job that has not started |
| 409 | `already_decided` | Another click or another admin answered first |
| 409 | `busy_try_again` | The follow-up worker is checking this complaint. Retry in a few seconds. |
| 413 | `photo_too_large` | A photo is over 5 MB or 50 million pixels |
| 415 | `photo_type` | Not a JPEG, PNG or WebP image, or damaged |
| 422 | `invalid_input` | A field is missing or not valid |
| 500 | `server_error` | Unexpected error. Details go to the server log only. |
| 503 | `service_down` | An MCP server or the photo storage cannot be reached |

Every endpoint can return `500`, and every endpoint that needs a login can return
`not_logged_in`. The sections below list only the other codes.

## 2. All endpoints

| Method and path | Roles | Purpose |
| --- | --- | --- |
| `GET /health` | Anyone | Is the API running? |
| `POST /auth/login` | Anyone | Log in |
| `GET /auth/me` | All | Current user |
| `GET /buildings` | All | Buildings for the complaint form |
| `POST /complaints` | Student | File a complaint, with photos |
| `GET /complaints` | All | List the complaints this user may see |
| `GET /complaints/{complaint_id}` | All | One complaint |
| `GET /complaints/{complaint_id}/trace` | Student, admin | Live agent steps |
| `POST /complaints/{complaint_id}/not-duplicate` | Student | Undo a wrong duplicate match |
| `POST /complaints/{complaint_id}/feedback` | Student | Rate the repair |
| `POST /complaints/{complaint_id}/reopen` | Student | Report that it is not fixed |
| `PATCH /complaints/{complaint_id}/status` | Technician | Start or finish a job |
| `POST /complaints/{complaint_id}/photos` | Technician | Add an "after" photo |
| `POST /complaints/{complaint_id}/retry` | Admin | Continue a failed graph run |
| `GET /approvals` | Admin | Approval queue |
| `POST /approvals/{approval_id}/decision` | Admin | Approve, edit, reject or fix |
| `GET /technicians` | Admin | Technicians, for the edit form |
| `GET /technicians/{technician_id}/slots` | Admin | Free slots, for the edit form |
| `GET /notifications` | All | Own inbox |
| `POST /notifications/{notification_id}/read` | All | Mark own message as read |
| `GET /audit-log` | Admin | Everything that happened |
| `GET /dashboard` | Admin | Totals and warnings |

## 3. Login

### `POST /auth/login`

```json
{"email": "s01@example.test", "password": "..."}
```

Response `200`:

```json
{
  "access_token": "eyJ...",
  "token_type": "bearer",
  "expires_in": 28800,
  "user": {"user_id": "S01", "role": "student", "name": "Student 01", "email": "s01@example.test",
           "building_id": "H02", "room_number": "214"}
}
```

Errors: `wrong_login`, `invalid_input`. A token lasts 8 hours. To log out, the frontend
deletes the token. There is no sign-up, because all accounts are synthetic.

### `GET /auth/me`

Response `200`: the same `user` object.

### `GET /buildings`

Response `200`, without pages:

```json
{"items": [{"building_id": "H02", "name": "Chandrashekhar Azad", "kind": "hostel"}]}
```

### `GET /health`

Response `200`: `{"status": "ok"}`

## 4. Complaints

### `POST /complaints`

Role: student. Sent as `multipart/form-data`, because it carries photos.

| Field | Required | Rule |
| --- | --- | --- |
| `description` | Yes | 1 to 2000 characters |
| `building_id` | Yes | An ID from `GET /buildings` |
| `room_number` | No | Text, never a number. For a hostel it must be one of its rooms, such as `214`, `1214` or `G102`. The rules are in `data/seed/room_rules.py`. |
| `window_start`, `window_end` | No, but send both or neither | In the future, whole minutes, at most 7 days apart. If left out, the API uses the next 7 days. |
| `photos` | No | Up to 3 images, 5 MB each. Location and other hidden data are removed. |

Response `201`: the complaint, as in `GET /complaints/{complaint_id}`, with status
`registered` and stage `analysing`. The API saves the complaint first and starts the graph
in the background, so the student never waits for the agents.

Errors: `not_allowed`, `photo_too_large`, `photo_type`, `invalid_input`, `service_down`.

### `GET /complaints`

Optional filters: `status`, `building_id`, `category`, `priority`, `workflow_stage`. Newest
first. Results are limited to what the user may see, whatever filters they send.

Response `200`:

```json
{
  "items": [
    {"complaint_id": "CF-1201", "description": "Fan is noisy", "summary": "Ceiling fan is noisy and slow",
     "category": "Electrical", "priority": "high", "is_emergency": false,
     "building_id": "H02", "building_name": "Chandrashekhar Azad", "room_number": "214",
     "status": "registered", "resolution": null, "workflow_stage": "awaiting_approval",
     "appointment": null, "due_at": null, "created_at": "2027-01-03T10:00:00+05:30"}
  ],
  "page": 1, "page_size": 20, "total": 1
}
```

Errors: `invalid_input`.

### `GET /complaints/{complaint_id}`

Response `200`: all the list fields, plus:

```json
{
  "student_window": {"start": "2027-01-04T14:00:00+05:30", "end": "2027-01-04T17:00:00+05:30"},
  "department": {"department_id": "D01", "name": "Electrical Maintenance"},
  "photos": [{"photo_id": "7c1e...", "kind": "before", "url": "https://...", "created_at": "2027-01-03T10:00:00+05:30"}],
  "appointment": {"technician_id": "T02", "technician_name": "Technician 02",
                  "start": "2027-01-04T14:00:00+05:30", "end": "2027-01-04T14:30:00+05:30"},
  "duplicate_of": null,
  "resolution_note": null,
  "resolved_at": null,
  "rating": null,
  "feedback": null,
  "cycle_id": "1",
  "admin": null
}
```

- `appointment` stays `null` until an admin has approved it. The list returns it in the same
  form, so technicians can see their job times.
- `photos[].url` is a private link that works for 5 minutes. It needs no login, because an
  `<img>` tag cannot send one, so use it exactly as it is. An expired link returns `404`;
  load the complaint again to get a new one.
- `duplicate_of` is `{"complaint_id": "CF-1190", "status": "assigned"}` for a linked
  complaint. It contains nothing else, because the original may belong to another student.
- `admin` is filled in only for admins: `{"student_id": "S01", "severity": "high",
  "remind_at": null, "linked_complaints": ["CF-1205"]}`.

Errors: `not_found`.

### `POST /complaints/{complaint_id}/not-duplicate`

Role: student. No body. Allowed only while the complaint is linked to another and not
resolved. Starts a new graph run without the duplicate check.

Response `202`: `{"complaint_id": "CF-1201", "cycle_id": "2", "workflow_stage": "analysing"}`

Errors: `not_allowed`, `not_found`, `wrong_state`.

### `POST /complaints/{complaint_id}/feedback`

Role: student. Allowed only when the complaint is resolved as `repaired`.

```json
{"rating": 5, "feedback": "Quick and polite."}
```

Response `200`: `{"complaint_id": "CF-1201", "rating": 5, "feedback": "Quick and polite."}`

Errors: `not_allowed`, `not_found`, `wrong_state`, `invalid_input`.

### `POST /complaints/{complaint_id}/reopen`

Role: student. Allowed only when the complaint is `resolved`.

```json
{"reason": "The fan stopped again.", "window_start": "2027-01-06T14:00:00+05:30", "window_end": "2027-01-06T17:00:00+05:30"}
```

The time window follows the same rules as a new complaint. The API clears the old
resolution, technician, duplicate link and deadline, then starts a new graph run. The reason
goes to the audit log and is added to the description the agents read.

Response `202`: `{"complaint_id": "CF-1201", "status": "registered", "cycle_id": "2", "workflow_stage": "analysing"}`

Errors: `not_allowed`, `not_found`, `wrong_state`, `busy_try_again`, `invalid_input`.

## 5. Technician updates

### `PATCH /complaints/{complaint_id}/status`

Role: technician, own jobs only.

```json
{"status": "resolved", "note": "Replaced the capacitor."}
```

`note` has at most 500 characters.

Only `assigned` to `in_progress` and `in_progress` to `resolved` are allowed. `note` is
optional and is used only with `resolved`. When a job is resolved, the API:

1. closes the booking with the Scheduling tool `complete_appointment`
2. sets `resolution` to `repaired` and saves `note` as `resolution_note`, also for linked
   duplicates
3. notifies every student involved

Response `200`: `{"complaint_id": "CF-1201", "status": "resolved", "resolution": "repaired", "resolved_at": "2027-01-04T14:25:00+05:30"}`

Errors: `not_allowed`, `not_found`, `wrong_state`, `busy_try_again`, `invalid_input`,
`service_down`.

### `POST /complaints/{complaint_id}/photos`

Role: technician, own jobs only, while `in_progress` or `resolved`. Sent as
`multipart/form-data` with one `photo`. It is saved as an "after" photo.

Response `201`: one photo object, as in the complaint detail.

Errors: `not_allowed`, `not_found`, `wrong_state`, `photo_too_large`, `photo_type`,
`invalid_input`, `service_down`.

## 6. Live agent trace

### `GET /complaints/{complaint_id}/trace?after=0`

Roles: student (own) and admin. Returns steps with an `id` above `after`, oldest first, at
most 100.

```json
{
  "items": [
    {"id": 501, "created_at": "2027-01-03T10:00:02+05:30", "cycle_id": "1", "node": "analyse",
     "event": "node_finished", "message": "We read your complaint. Category: Electrical.", "details": null}
  ],
  "last_id": 501,
  "workflow_stage": "investigating"
}
```

- **Students** get only steps that have a student-friendly message, and `details` is always
  `null`. They never see the proposal before it is approved.
- **Admins** get every step. `message` can be `null`, and `details` holds the step's result, such
  as the department or the slot. Written reasons are in `GET /approvals`. Tool calls are not logged yet.
- **Events:** each step has one row, `node_finished` or `failed`. The two steps that wait for an
  admin have `paused` and then `resumed`. `node_started` is not logged, because `workflow_stage`
  already shows the running step.

**Live updates:** the frontend asks again every 2 seconds with `after=last_id`, and stops
when the stage is `done` or `failed`. At `awaiting_approval` or `needs_admin_review`, every
15 seconds is enough. We chose this over a streaming connection because the browser's
built-in `EventSource` cannot send our login header, and polling is easier to build and
debug.

Errors: `not_allowed`, `not_found`, `invalid_input`.

### `POST /complaints/{complaint_id}/retry`

Role: admin. No body. Allowed only at stage `failed`. The graph continues from the step that
failed.

Response `202`: `{"complaint_id": "CF-1201", "workflow_stage": "routing"}`

Errors: `not_allowed`, `not_found`, `wrong_state`.

## 7. Approvals

The queue holds both kinds of pause: `approval` (check a proposal) and `admin_review` (fix
something the agents could not decide).

### `GET /approvals`

Optional filters: `state` (`pending`, the default, or `decided`) and `kind`. Emergencies come
first, then higher priority, then the longest waiting.

```json
{
  "items": [
    {"approval_id": "3fa8...", "kind": "approval", "complaint_id": "CF-1201",
     "description": "My hostel room fan is not working properly and makes a loud noise.",
     "building_name": "Chandrashekhar Azad", "room_number": "214", "is_emergency": false, "priority": "high",
     "waiting_since": "2027-01-03T10:00:20+05:30",
     "proposal": {
       "type": "approval", "complaint_id": "CF-1201",
       "summary": "Ceiling fan is noisy and slow", "priority": "high",
       "location": {"building_id": "H02", "room_number": "214"},
       "recurring_count": 6,
       "similar_complaints": [{"complaint_id": "CF-1190", "status": "assigned",
                               "description": "Fan not working", "room_number": "310", "similarity": 0.91}],
       "routing_reason": "Electrical fault in a hostel room",
       "scheduling_reason": "T02 has 1 active jobs. Selected by workload, then earliest opening.",
       "reservation": {"reservation_id": "0b8f...", "complaint_id": "CF-1201", "technician_id": "T02",
                       "status": "held", "start": "2027-01-04T14:00:00+05:30",
                       "end": "2027-01-04T14:30:00+05:30", "expires_at": "2027-01-03T10:15:00+05:30"},
       "notice": null},
     "decision": null}
  ],
  "page": 1, "page_size": 20, "total": 1
}
```

For an `admin_review`, `proposal` is
`{"type": "admin_review", "complaint_id": "CF-1201", "step": "route", "reason": "...",
"similar_complaints": [], "reservation": null}`.

Once decided, `decision` is `{"action": "approve", "decided_by": "A01", "decided_at": "...",
"technician_id": "T02", "start": "...", "end": "...", "values": null, "reason": null}`.

Errors: `not_allowed`, `invalid_input`.

### `POST /approvals/{approval_id}/decision`

Role: admin. The body depends on the kind of pause.

| Kind | Body |
| --- | --- |
| `approval` | `{"action": "approve"}` |
| `approval` | `{"action": "edit", "technician_id": "T01", "start": "...", "end": "...", "reason": "Knows this hostel"}` |
| `approval` | `{"action": "reject", "reason": "Not a campus building"}` |
| `admin_review` | `{"action": "continue", "values": {...}}` |
| `admin_review` | `{"action": "close", "reason": "Test complaint"}` |

`reason` is required for `reject` and `close`, and optional for `edit`. Both `reject` and
`close` set the complaint, and any duplicates linked to it, to `resolved` with the resolution
`rejected`.

`values` depends on the `step` in the proposal:

| `step` | `values` |
| --- | --- |
| `analyse` | `{"category": "Electrical", "severity": "high", "summary": "...", "is_emergency": false}` |
| `investigate` | `{"duplicate_of": "CF-1190"}` or `{"duplicate_of": null}` |
| `route` | `{"department_id": "D01", "priority": "high"}` |
| `schedule`, no slot | `{"student_window": {"start": "...", "end": "..."}}` |
| `schedule`, old hold does not match | `{"release_hold": true}` |

Response `202`: `{"approval_id": "3fa8...", "complaint_id": "CF-1201", "action": "approve"}`

`202` means the decision is saved and the graph is continuing. The booking is **not** done
yet. If the slot was taken meanwhile, a new item appears in the queue with a `notice`.

Errors: `not_allowed`, `not_found`, `already_decided`, `invalid_input`.

### `GET /technicians`

Role: admin. Optional filter: `department_id`. Response `200`, without pages:

```json
{"items": [{"technician_id": "T02", "name": "Technician 02", "department_id": "D01",
            "specialization": "Electrical", "availability": "available", "active_jobs": 1}]}
```

`active_jobs` counts the shared database, so it includes the newest bookings.

Errors: `not_allowed`, `service_down`.

### `GET /technicians/{technician_id}/slots`

Role: admin. Required: `window_start`, `window_end`, `duration_minutes` (1 to 480). Uses the
Scheduling tool `get_available_slots`.

Response `200`: `{"items": [{"start": "2027-01-04T14:00:00+05:30", "end": "2027-01-04T14:30:00+05:30"}]}`

Errors: `not_allowed`, `not_found`, `invalid_input`, `service_down`.

## 8. Notifications

### `GET /notifications`

The recipient always comes from the token. Optional filter: `unread=true`. Newest first.

```json
{
  "items": [
    {"notification_id": 88, "complaint_id": "CF-1201", "kind": "assignment_confirmed",
     "subject": "CF-1201: Assignment confirmed", "message": "The approved maintenance assignment is confirmed.",
     "created_at": "2027-01-03T10:05:00+05:30", "read_at": null}
  ],
  "page": 1, "page_size": 20, "total": 1
}
```

Errors: `invalid_input`.

### `POST /notifications/{notification_id}/read`

No body. Repeating it is harmless.

Response `200`: `{"notification_id": 88, "read_at": "2027-01-03T10:06:00+05:30"}`

Errors: `not_found`.

## 9. Audit log and dashboard

### `GET /audit-log`

Role: admin. Optional filters: `complaint_id`, `actor_id`, `event`, `from`, `to`. Newest
first. `from` and `to` need an offset and are included. There is no endpoint to change or delete entries.

```json
{
  "items": [
    {"id": 512, "created_at": "2027-01-03T10:04:00+05:30", "complaint_id": "CF-1201", "cycle_id": "1",
     "actor_type": "user", "actor_id": "A01", "event": "decision_made", "details": {"action": "approve"}}
  ],
  "page": 1, "page_size": 20, "total": 1
}
```

`actor_type` is `user`, `agent` or `system`. The full list of events is in `database.sql`.

Errors: `not_allowed`, `invalid_input`.

### `GET /dashboard`

Role: admin. Optional: `days` (1 to 365, default 30). It counts complaints created in that
period, except the three "right now" values.

```json
{
  "days": 30,
  "right_now": {"pending_approvals": 3, "overdue": 2, "failed_runs": 0},
  "by_status": {"registered": 12, "assigned": 9, "in_progress": 6, "resolved": 30},
  "average_resolution_hours": 41.5,
  "average_rating": 4.2,
  "departments": [
    {"department_id": "D01", "name": "Electrical Maintenance", "open": 8, "resolved": 14, "average_resolution_hours": 36.0}
  ],
  "recurring": [
    {"building_id": "H02", "building_name": "Chandrashekhar Azad", "category": "Electrical", "count": 6}
  ]
}
```

- `recurring` lists each building and category with 3 or more complaints. Linked duplicates
  are not counted.
- Averages are `null` when there is no data. Old seed complaints have no resolution time, so
  they are left out of the averages. Rejected complaints are too.

Errors: `not_allowed`, `invalid_input`.

## 10. Same thing, different name

Most names are the same everywhere. These are the exceptions. The API code does the
conversion, so the frontend only ever sees the first column.

| API | Graph state | MCP tools today | Database |
| --- | --- | --- | --- |
| `building_id` | `location["building_id"]` | `building_id` | `building_id` |
| `room_number` | `location["room_number"]` | `room_number` | `room_number` |
| `student_window.start`, `.end` | `student_window` | `window_start`, `window_end` | `complaints.window_start`, `window_end` |
| `start`, `end` of a booking | `start`, `end` | `start`, `end` | `reservations.starts_at`, `ends_at` |
| `action`: `approve` or `edit` | `decision["action"]` | `decision`: `approved` | `approvals.action` |
| `values` in a decision | Copied into the fields it fixes | None | `approvals.review_values` |
| `reason` in a decision | `decision["reason"]` or `review["admin_reason"]` | `reason` in `close_complaint` | `approvals.reason`, then `complaints.resolution_note` |
| `waiting_since` in the queue | None | None | `approvals.created_at` |
| `note` in a status update | None | None | `complaints.resolution_note` |
| `photos[].url`, a short-lived link | `photo_paths` | None | `complaint_photos.storage_path` |
| `notification_id` | None | `notification_id` | `notifications.id` |
| `node` in the trace | The node's name | None | `audit_log.actor_id` |
| `message` in the trace | None | None | `audit_log.public_message` |

`end` is a reserved word in PostgreSQL, which is why the database uses `starts_at` and
`ends_at`.

One value also differs until the Notification server uses the shared database:

- **Notification time:** the Notification server returns UTC without an offset, such as
  `2027-01-03 04:35:00`. The API must return it with one.
