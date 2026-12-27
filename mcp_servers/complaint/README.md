# Complaint MCP server

Registers complaints and saves what the agents find out about them. It uses the shared
PostgreSQL database from [docs/database.sql](../../docs/database.sql) and runs on
`http://127.0.0.1:8003/mcp`.

## Tools

| Tool | Purpose | Who uses it |
| --- | --- | --- |
| `create_complaint` | Register a new complaint | API |
| `get_complaint` | Look up one complaint | API |
| `save_analysis` | Save the analysis and create the embedding | `analyse`, `admin_review` |
| `find_similar_complaints` | Find open complaints about the same thing | `investigate` |
| `save_routing` | Save the department and priority | `route`, `admin_review` |
| `link_duplicate` | Link a complaint to the original one | `link_duplicate` |
| `close_complaint` | Reject a complaint after an admin decided to | `close` |
| `set_follow_up_plan` | Save the deadline and who is told | `follow_up` |
| `claim_follow_up` | Reserve a complaint for one follow-up check | Follow-up worker |
| `save_follow_up` | Record what was sent and end the claim | Follow-up worker |

All inputs are text unless the table says otherwise. Times need an offset, such as
`2026-12-28T16:00+05:30`, and are returned in campus time.

### `create_complaint`

| Input | Rule |
| --- | --- |
| `student_id` | An active student, such as `S01` |
| `building_id` | Such as `H02` |
| `description` | 1 to 2000 characters |
| `room_number` | Optional. In a hostel it must be a real room. |
| `window_start`, `window_end` | Optional, but give both or neither. Whole minutes, in the future, at most 7 days apart. |

**Output:** the complaint, the same as `get_complaint`. The status is `registered`.

### `get_complaint`

**Input:** `complaint_id`

**Output:** `complaint_id`, `student_id`, `building_id`, `room_number`, `description`,
`window_start`, `window_end`, `category`, `severity`, `summary`, `is_emergency`, `department_id`,
`priority`, `duplicate_of`, `status`, `resolution`, `resolution_note`, `resolved_at`,
`assigned_technician_id`, `cycle_id`, `workflow_stage`, `due_at`, `created_at`, `updated_at`.
Values that are not known yet are `null`.

### `save_analysis`

| Input | Rule |
| --- | --- |
| `complaint_id` | Must be `registered` |
| `category` | `Electrical`, `Plumbing`, `Civil`, `Housekeeping`, `Network and IT` or `Other` |
| `severity` | `low`, `medium` or `high` |
| `summary` | 1 to 200 characters. The embedding is made from this text. |
| `is_emergency` | `true` or `false` |

**Output:** the same five values. If the embedding fails, nothing is saved.

### `find_similar_complaints`

**Input:** `complaint_id`. Its analysis must be saved first.

**Output:**

- `similar_complaints`: at most 5 open complaints from the same building and category. Those from
  the same room come first, then the others. Each group starts with the most similar. Each has `complaint_id`, `status`, `description`, `room_number` and `similarity`
  (1 means the same meaning). Linked duplicates are left out.
- `recurring_count`: complaints in the same building and category in the last 30 days, including
  this one but not linked duplicates.

The tool does not decide what is a duplicate. That is the Investigation agent's job.

### `save_routing`

**Input:** `complaint_id` (must be `registered`), `department_id` such as `D01`, and `priority`
(`low`, `medium` or `high`)

**Output:** the same three values

### `link_duplicate`

**Input:** `complaint_id` (must be `registered`) and `duplicate_of`, an open complaint in the same
building and category that is not a duplicate itself

**Output:** the same two values

### `close_complaint`

**Input:** `complaint_id` (must be `registered`) and `reason`, 1 to 500 characters

**Output:** `complaint_id`, `status` (`resolved`), `resolution` (`rejected`), `resolution_note`,
`resolved_at` and `linked_complaints`, the duplicates that are linked to it. Open ones are closed too.

### `set_follow_up_plan`

| Input | Rule |
| --- | --- |
| `complaint_id` | Must be `assigned` or `in_progress` |
| `cycle_id` | The complaint's current cycle, such as `1` |
| `due_at` | When the problem is escalated |
| `remind_at` | When the reminder is sent, before `due_at` |
| `reminder_recipient_id`, `escalation_recipient_id` | Active users, such as `T01` and `A01` |

**Output:** the same six values. The plan cannot change after a message was sent in this cycle.

### `claim_follow_up`

**Input:** `complaint_id`. It must have a plan and not be a linked duplicate.

**Output:** `complaint_id`, `status`, `cycle_id`, `due_at`, `remind_at`, `reminder_recipient_id`,
`escalation_recipient_id`, `follow_up_events`, `follow_up_claim_id` and `follow_up_claimed_until`.

A claim lasts up to 60 seconds. Until it ends, nobody else can claim, close or link the complaint.
If the complaint is already resolved, the claim values are `null` and there is nothing to save.

### `save_follow_up`

| Input | Rule |
| --- | --- |
| `complaint_id` | The claimed complaint |
| `follow_up_claim_id` | From `claim_follow_up` |
| `follow_up_events` | An object with one entry per message, or `{}` if nothing was sent. The key is the `event_id`. Each entry has `event_id`, `kind` (`reminder` or `escalation`), `cycle_id`, `recipient_id`, `checked_at` and `notification_id` (a number). |

**Output:** `complaint_id` and `follow_up_events`, the full history. Old events are never changed
or removed.

### Safe to repeat

Repeating a call with the same values is safe for every tool except `create_complaint`, which
creates a second complaint, and `claim_follow_up`, which answers `Busy:` until the claim ends.
Repeating `save_follow_up` with `{}` reports that the claim has ended, which is harmless.

### Who may call it

The server does not check who is calling. The API must take `student_id` from the login and must
check that students open only their own complaints.

Other servers that change the status in the database, such as the planned `create_assignment`,
must also wait while `follow_up_claimed_until` is in the future.

### Errors

| Message | Meaning | What to do |
| --- | --- | --- |
| Starts with `Service unavailable:` | The database or the embedding model cannot be reached | Try again |
| Starts with `Busy:` | The follow-up worker is checking this complaint | Try again in a few seconds |
| Anything else | The request breaks a rule, such as an unknown ID | Do not repeat the same request |

Agents call the tools through `call_complaint_tool` in
[complaint_client.py](../../backend/agents/complaint_client.py). It turns the first kind into a
`ConnectionError`, which LangGraph can retry, and all others into a `ToolError`.

## Embeddings

[embedding.py](embedding.py) uses `gemini-embedding-2` with 768 numbers. Embeddings from different
models cannot be compared, so changing the model means creating all of them again.

On the free Gemini plan, Google may use the text to improve its products. That is fine for our
synthetic data, but not for real complaints.

## Run

You need Docker, and `GOOGLE_API_KEY` and `DATABASE_URL` in `.env`. Run these from the repository
root:

```bash
docker compose up -d --wait
python -m mcp_servers.complaint.load_database
python -m mcp_servers.complaint.server
```

`load_database` creates the tables, loads the seed data and adds the missing embeddings. It is
safe to run again. To use another PostgreSQL database with pgvector, such as Supabase, change
`DATABASE_URL`.

## Test

```bash
TEST_DATABASE_URL=postgresql://fixflow:fixflow@127.0.0.1:5432/fixflow \
  python -m unittest tests.test_complaint -v
```

The tests create their own database on that server and delete it afterwards. They need no API key.
Without `TEST_DATABASE_URL` they are skipped.
