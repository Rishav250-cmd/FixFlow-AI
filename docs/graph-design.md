# Graph design

This is the design for the LangGraph orchestrator: the shared state, the nodes, the
branches, the approval pause and the MCP tools each agent needs. It is built in
`backend/orchestrator/graph.py`, and [graph-diagram.md](graph-diagram.md) is drawn from that code.

| Part | State |
| --- | --- |
| `analyse`, `investigate`, `route`, `schedule`, `link_duplicate` | Work |
| `approval`, `admin_review` | Work. Admins answer them through `POST /approvals/{approval_id}/decision`. |
| `confirm`, `follow_up`, `close` | Work |
| Saved runs | In PostgreSQL. Paused and interrupted runs survive a restart of the API. |
| Follow-up worker, outside the graph | Works with real complaints, see section 8 |
| "Try again" for a failed run | Not built |
| Knowledge Base, emergency fast-path | Not built |

It builds on [backend-integration.md](backend-integration.md) and keeps the field names
already used by the Scheduling and Follow-up agents. The matching endpoints are in
[api-contract.md](api-contract.md) and the tables are in [database.sql](database.sql).

## 1. The idea in one minute

The API saves the complaint and starts the graph. Five agents work on it in order. The
graph stops before anything is booked and waits for an admin. After approval it confirms
the booking, tells the student and technician, sets the deadline and ends. A separate
worker, which already exists, checks deadlines after that.

One rule keeps this simple: **the LLM only fills in a small form, and our Python code
calls the MCP tools.** For example, the LLM answers "Electrical, high severity", and code
saves that through the Complaint server. A student's text can therefore never talk the
LLM into calling a tool.

## 2. LangGraph choices in plain words

| Choice | What it means | Why we use it |
| --- | --- | --- |
| `StateGraph` | A flowchart that runs. We draw the boxes and arrows ourselves. | The steps are always in the same order. The Day 1 demos used `create_react_agent`, where the LLM picks the next step. That is harder to test and could skip approval. |
| State (`TypedDict`) | One shared dictionary that travels through the graph. | Each agent reads what earlier agents found. |
| Node | One async Python function. It returns only the fields it changed. | Each agent can be written and tested alone. |
| Edge | An arrow: "after this, always go there". | Used where there is no choice to make. |
| Conditional edge | A small function that reads the state and names the next node. | All branches are plain `if` statements that we can unit test. |
| Checkpointer | Saves the state after every step. | A paused complaint survives a server restart. |
| Thread | The saved history of one run, found by its `thread_id`. | Each complaint has its own, so runs never mix. |
| `interrupt()` | Pauses the graph and hands a question to our API. | This is the approval pause. It can last minutes or days. |
| `Command(resume=...)` | Restarts a paused graph with the answer. | This is how the admin's decision gets in. |
| `RetryPolicy` | Runs a node again after certain errors. | Covers short network failures. |

We use no subgraphs, parallel nodes or custom reducers. A new value simply replaces the
old one, which is LangGraph's default.

## 3. Nodes and edges

```mermaid
flowchart TD
    START([Complaint saved by API]) --> analyse[analyse<br/>LLM]
    analyse -->|valid| investigate[investigate<br/>LLM]
    analyse -->|invalid twice or unsure| admin_review
    analyse -.->|later: emergency| emergency[emergency fast-path<br/>not in first build]
    emergency -.-> route

    investigate -->|new problem| route[route<br/>LLM]
    investigate -->|duplicate found| link_duplicate[link_duplicate]
    investigate -->|invalid twice| admin_review

    route -->|valid| schedule[schedule]
    route -->|invalid twice or unsure| admin_review

    schedule -->|slot held| approval{{approval<br/>PAUSE}}
    schedule -->|no slot or old hold| admin_review{{admin_review<br/>PAUSE}}
    schedule -->|already confirmed| confirm

    approval -->|approve or edit| confirm[confirm]
    approval -->|reject| close[close]

    confirm -->|booked| follow_up[follow_up]
    confirm -->|slot lost| schedule

    admin_review -->|fixed| next([Continues at the next step,<br/>see section 5])
    admin_review -->|close| close

    link_duplicate --> END([End])
    close --> END
    follow_up --> END
```

| Node | Type | What it does |
| --- | --- | --- |
| `analyse` | Agent, LLM | Reads the text and photos. Gives category, severity, summary, emergency flag and confidence. |
| `investigate` | Agent, LLM | Fetches similar complaints and guidelines. Decides whether this is a duplicate and counts repeat faults. |
| `route` | Agent, LLM | Picks the department and priority. Code checks that the department exists and looks up the repair duration. |
| `schedule` | Agent, plain code | Builds the request and calls the existing `propose_schedule()`. The result is a 15-minute hold. |
| `approval` | Pause | Shows the proposal to an admin and waits. |
| `admin_review` | Pause | Asks an admin to fix something the graph could not decide. |
| `confirm` | Plain code | Secures the slot, confirms it, creates the assignment and sends the notices. |
| `follow_up` | Agent, plain code | Saves the deadline, reminder time and recipients for the worker. |
| `link_duplicate` | Plain code | Links the complaint to the original one and tells the student. |
| `close` | Plain code | Releases any hold, marks the complaint as rejected with a reason and tells the student. |

## 4. Shared state

The state holds IDs and short facts. Photos stay in private storage and only their paths are
here, because the whole state is saved after every step. `analyse` gets a short-lived link
when it needs to read one.

### Set by the API at the start

| Field | Type | Read by |
| --- | --- | --- |
| `complaint_id` | `str`, such as `CF-1201` | All nodes |
| `cycle_id` | `str`, `"1"` for the first run and `"2"` after a reopen | `follow_up`, `link_duplicate`, `close` |
| `student_id` | `str` | `confirm`, `link_duplicate`, `close` |
| `description` | `str` | `analyse`, `investigate` |
| `photo_paths` | `list[str]`, may be empty | `analyse` |
| `location` | `dict`: `building_id`, such as `H02`, and `room_number` | `analyse`, `investigate`, `approval` |
| `student_window` | `dict`: `start`, `end` with time zone offsets, at most 7 days apart. `admin_review` replaces it when the admin enters a new window. | `schedule` |
| `created_at` | `str`, time with offset | `follow_up` |
| `skip_duplicate_check` | `bool`, normally `False` | `investigate` |

### Filled in by the graph

| Field | Type | Written by | Read by |
| --- | --- | --- | --- |
| `analysis` | `dict`: `category`, `severity`, `summary`, `is_emergency`, `confidence` | `analyse`, `admin_review` | `investigate`, `route`, `approval` |
| `similar_complaints` | `list[dict]`: `complaint_id`, `status`, `description`, `room_number`, `similarity` | `investigate` | `route`, `approval`, `admin_review` |
| `recurring_count` | `int`, complaints in the same building and category in the last 30 days | `investigate` | `route`, `approval` |
| `guidelines` | `list[str]`, short passages | `investigate` | `route` |
| `duplicate_of` | `str` or `None` | `investigate`, `admin_review` | Edge after `investigate`, `link_duplicate` |
| `routing` | `dict`: `department_id`, `priority`, `reason`, `duration_minutes` | `route`, `admin_review` | `schedule`, `approval`, `follow_up` |
| `scheduling_result` | `dict` returned by the existing agent: `complaint_id`, `department_id`, `status`, `reason`, `reservation` | `schedule` | Edge after `schedule`, `approval`, `admin_review`, `confirm`, `close` |
| `decision` | `dict`: `action`, `approval_id`, `technician_id`, `start`, `end`, `reason` | `approval` | Edge after `approval`, `confirm`, `close` |
| `assignment` | `dict` or `None`: `reservation_id`, `technician_id`, `start`, `end`, `decided_by` | `confirm` | Edge after `confirm`, `follow_up` |
| `notice` | `str` or `None`, such as "The approved slot was taken" | `confirm` | `approval` |
| `review` | `dict` or `None`: `step` and `reason` (why the graph stopped), then `action` and `admin_reason` once answered | `analyse`, `investigate`, `route`, `schedule`, `admin_review` | Edges after those nodes, `admin_review`, `close` |
| `outcome` | `str`: `assigned`, `duplicate` or `rejected` | `follow_up`, `link_duplicate`, `close` | API |

Allowed values:

- `category`: `Electrical`, `Plumbing`, `Civil`, `Housekeeping`, `Network and IT` (as in
  the seed data), plus `Other`
- `severity` and `priority`: `low`, `medium`, `high`
- `review`: each of the four agents sets it to `None` when it succeeds, so an old problem
  never causes a wrong turn

**Two different "statuses".** The complaint's own `status` has four values: `registered`,
`assigned`, `in_progress`, `resolved`. The Follow-up agent already accepts all four. A
separate `resolution` column says whether a resolved complaint was `repaired` or `rejected`.
Progress inside the graph, such as "awaiting approval", goes in another column,
`workflow_stage`. The API updates it as the graph moves.

## 5. Branches

### Duplicate found

1. Code asks the Complaint server for similar **open** complaints in the **same building and
   category**. The server compares embeddings (lists of numbers that capture meaning) and
   returns the 5 closest.
2. The LLM picks one of those IDs or none. It also sees the room numbers, because a broken
   fan in two different rooms is two problems. Code rejects any ID that was not in the list.
3. If one was picked, the graph goes to `link_duplicate` and ends. The original complaint
   carries on, and its updates also go to this student. When the original is resolved or
   rejected, its linked duplicates get the same result.

If the match was wrong, the student taps "Not the same problem". The API then starts a new
run with the next `cycle_id` and `skip_duplicate_check=True`, so a wrong match cannot bury
a real complaint.

### Admin approves, edits or rejects

| Action | What happens |
| --- | --- |
| Approve | `confirm` uses the live hold. If it expired, it holds the same technician and time again. |
| Edit | `confirm` releases the old hold and holds the technician and time the admin chose. The edit counts as approval of exactly those details, so there is no second click. |
| Reject | `close` releases the hold and sets the complaint to `resolved` with the resolution `rejected` and the admin's reason. The student can reopen it. |

If the approved slot is no longer free, `confirm` releases any hold it still has, writes a
`notice` and goes back to `schedule`. The new proposal needs a new approval. The graph
never swaps in another slot by itself.

### Invalid LLM output

The three LLM nodes share one helper, which works inside the node:

1. Ask the LLM to fill in a Pydantic form (a class that lists the allowed fields and
   values).
2. If the answer does not fit, ask **once** more and include the error message.
3. If it fails again, set `review` and let the edge go to `admin_review`.

The retry is a simple loop in the helper. Making it a graph branch would add three more
arrows and a counter for no benefit.

`analyse` also goes to `admin_review` when `confidence` is below 0.6. That number is a
starting guess. Tune it with the 30 sample complaints. The unsure answer stays in the state as a
suggestion for the admin and is not saved to the complaint.

`route` goes to `admin_review` when the LLM answers that no department clearly fits. Nothing is
saved then.

### After admin review

The admin sends either `close` or `continue` with the missing values. The next node
depends on `review["step"]`:

| Step that failed | Admin supplies | Continues at |
| --- | --- | --- |
| `analyse` | Category, severity and summary | `investigate` |
| `investigate` | The original complaint's ID, or none | `link_duplicate` or `route` |
| `route` | Department and priority | `schedule` |
| `schedule`: no slot | A new time window agreed with the student | `schedule` |
| `schedule`: old hold does not match | Permission to release that hold | `schedule` |

`admin_review` saves the admin's values with the same tool the failed agent would have
used.

### Emergency fast-path (later)

The first build already stores `analysis["is_emergency"]` and shows those complaints first
in the approval queue. To add the fast-path later:

- Add one node, `emergency`, that alerts the admins immediately.
- Add one `if` in the function that chooses the step after `analyse`.
- Continue at `route`, skipping the duplicate check.

An admin still approves the technician. Only the alert skips the queue.

### When a server or the LLM is down

This is different from a bad answer. `RetryPolicy` runs the node up to 3 times for
connection errors. If it still fails, the run stops, the API sets `workflow_stage` to
`failed`, and the admin gets a "Try again" button. The run continues from the failed node
because earlier steps are saved.

LangGraph's default policy does not retry `RuntimeError`. The existing `ToolError` is one,
so a rule such as "slot overlaps" is correctly not retried.

## 6. The approval pause

### Pausing

`schedule` makes the hold, and `approval` is a separate node that does nothing except
pause. This matters because **LangGraph runs a paused node again from its first line when
it resumes.** If the hold were made in the same node, it would be made twice. For the same
reason, `admin_review` calls its tools only after the pause.

The graph hands the API a proposal like this. The API saves it as a waiting row in the
`approvals` table, which is the admin's queue:

```json
{
  "type": "approval",
  "complaint_id": "CF-1201",
  "summary": "Ceiling fan is noisy and slow",
  "priority": "high",
  "location": {"building_id": "H02", "room_number": "214"},
  "recurring_count": 6,
  "similar_complaints": [
    {"complaint_id": "CF-1190", "status": "assigned", "description": "Fan not working",
     "room_number": "310", "similarity": 0.91}
  ],
  "routing_reason": "Electrical fault in a hostel room",
  "scheduling_reason": "T02 has 1 active jobs. Selected by workload, then earliest opening.",
  "reservation": {
    "reservation_id": "0b8f...", "complaint_id": "CF-1201", "technician_id": "T02",
    "status": "held", "start": "2027-01-04T14:00:00+05:30",
    "end": "2027-01-04T14:30:00+05:30", "expires_at": "2027-01-03T10:15:00+05:30"
  },
  "notice": null
}
```

For an `admin_review`, the graph sends `step`, `reason`, `similar_complaints` and any old
`reservation` instead, so the admin has what they need to fix the problem.

### Resuming

1. The admin presses a button. The API checks that the user is an admin.
2. The API checks that this exact pause is still open. LangGraph gives every pause its own
   ID. Allowing one decision per pause ID stops double clicks and outdated screens.
3. The API adds the decision to that row: who, when, technician and time.
4. The API resumes the same thread:

```python
await graph.ainvoke(
    Command(resume={interrupt_id: {"action": "approve", "approval_id": "...", "technician_id": "T02",
                                   "start": "...", "end": "...", "reason": None}}),
    config={"configurable": {"thread_id": "CF-1201:1"}},
)
```

If the server stops between steps 3 and 4, the API finds the saved decision and repeats
step 4.

### Keeping the approval trustworthy

Only the API writes to `approvals`, and only the logged-in admin endpoint fills in a decision.
The agents have no tool for it. The Scheduling server reads that table itself in
`read_admin_approval()` before confirming.

A hold lasts 15 minutes, so the hold ID may change before the admin answers. The approval
is therefore for a **complaint, technician, start and end**. The Scheduling server looks up
the hold, finds the complaint's latest decision and checks that these details match.

### Making `confirm` safe to repeat

If the server crashes halfway, `confirm` runs again from the top. Each step must be
harmless the second time:

1. Look up the active reservation. If it is already confirmed, skip to step 4.
2. Hold the approved slot if there is no live hold.
3. Confirm the reservation.
4. Create the assignment. The reservation ID is the key, so a repeat returns the same one.
5. Notify the student and technician with the event ID `assigned-<reservation_id>`. The
   Notification server already ignores repeats of the same event. The email addresses come
   from `create_assignment`. They are used here and not saved in the state.

## 7. Checkpointing

- **Thread ID:** `<complaint_id>:<cycle_id>`, such as `CF-1201:1`. A reopened complaint gets
  a new thread, and the old one stays as history.
- **Tests:** `InMemorySaver`. It needs no database, but forgets everything on exit.
- **Real app:** `ThreadSaver` in `backend/orchestrator/checkpoints.py`, in the same PostgreSQL
  database. It is `PostgresSaver` from `langgraph-checkpoint-postgres`, called through threads,
  because `AsyncPostgresSaver` does not work with the default event loop on Windows.
- **Its tables:** the saver creates them with `setup()`, so they are not in `database.sql`.
  They have their own schema, `langgraph`, because Supabase can expose `public` tables through
  its web API.
- **Supabase connection:** use the direct or session connection. The saver sets its schema once
  per connection, which does not suit the transaction pooler.
- **After a restart:** the API gives the graph `None` for runs that were in progress, which means
  "continue from the last checkpoint". A saved decision that the graph has not used yet is
  given to it again. Run only one copy of the API, or both would continue the same runs.

Checkpoints are the graph's private memory. The complaint tables are the official record,
and the frontend only ever reads those through the API.

## 8. Follow-up

The `follow_up` node only saves a plan, because a graph should not stay open for days. The
worker, `backend/jobs/follow_up.py`, then checks each case with the Follow-up agent. It runs as its
own program: `python -m backend.jobs.follow_up`.

| Value | Rule |
| --- | --- |
| `remind_at` | The end of the appointment |
| `due_at` | The later of `created_at` plus the time limit, or appointment end plus 1 hour |
| Time limit | High 24 hours, medium 72 hours, low 7 days. Starting values for the team to agree. |
| Reminder goes to | The assigned technician |
| Escalation goes to | The admin who approved the job, from `assignment["decided_by"]` |

The worker lists only open complaints that have a deadline and are not linked duplicates. It claims
each one with `claim_follow_up`, so its status cannot change during the check, and ends the claim
with `save_follow_up`. Two workers, or a worker that stops halfway, still send each message once.

**Known gap:** a complaint has no deadline until it is approved, so nothing chases a slow
admin. For now the approval queue shows how long each complaint has waited.

## 9. MCP tools for each agent

All agents call tools through `call_tool` in `backend/agents/mcp_client.py`, the one place that
knows the servers. A server that is down or not built is skipped when the tools are loaded. Only
a step that needs one of its tools fails, with a `ConnectionError` that LangGraph retries.

**In repo** means the tool exists today. **Proposed** means it is not built, and its owner
must confirm the name and fields. Krishna's current tool lists are in the repo, so only
new tools on those servers need Krishna's confirmation.

| Node | Server | Tool | Status |
| --- | --- | --- | --- |
| `analyse` | Complaint | `save_analysis(complaint_id, category, severity, summary, is_emergency)`, which also creates the embedding | In repo |
| `investigate` | Complaint | `find_similar_complaints(complaint_id)`, which also returns `recurring_count` | In repo |
| `investigate` | Knowledge Base | `search_guidelines(query, category)` | Proposed |
| `route` | Campus Directory | `list_departments()` | In repo |
| `route` | Complaint | `save_routing(complaint_id, department_id, priority)` | In repo |
| `schedule` | Campus Directory | `list_technicians(department_id)` | In repo |
| `schedule` | Maintenance | `get_technician_workload(technician_id)` | In repo |
| `schedule` | Scheduling | `get_active_reservation`, `get_available_slots`, `reserve_appointment_slot` | In repo |
| `confirm` | Scheduling | `get_active_reservation`, `reserve_appointment_slot`, `confirm_appointment`, `cancel_reservation` | In repo |
| `confirm` | Maintenance | `create_assignment(reservation_id)`, which also sets the complaint to `assigned`. Returns `assignment_id`, `decided_by` and `recipients` (user IDs mapped to email addresses). | In repo, to be confirmed by Krishna |
| `confirm` | Notification | `create_in_app_notification`, `send_email_notification` with `assignment_confirmed` | In repo |
| `follow_up` | Complaint | `set_follow_up_plan(complaint_id, cycle_id, due_at, remind_at, reminder_recipient_id, escalation_recipient_id)` | In repo |
| `link_duplicate` | Complaint | `link_duplicate(complaint_id, duplicate_of)` | In repo |
| `close` | Scheduling | `cancel_reservation(reservation_id)` | In repo |
| `close` | Complaint | `close_complaint(complaint_id, reason)`, which sets `resolved` and `rejected`, also for linked duplicates | In repo |
| `link_duplicate`, `close` | Notification | `create_in_app_notification` with `status_update` | In repo |
| `admin_review` | Complaint, Scheduling | `save_analysis`, `save_routing`, `cancel_reservation` | As above |

Outside the graph:

| Used by | Server | Tool | Status |
| --- | --- | --- | --- |
| API, new complaint | Complaint | `create_complaint(student_id, building_id, description, room_number, window_start, window_end)` | In repo |
| API | Complaint | `get_complaint(complaint_id)` | In repo |
| Follow-up worker | Complaint | `claim_follow_up(complaint_id)` and `save_follow_up(complaint_id, follow_up_claim_id, follow_up_events)`. A short claim blocks status changes during a check. | In repo |
| Follow-up worker | Notification | `create_in_app_notification` with `reminder` or `escalation` | In repo |
| API, when a job is done | Scheduling | `complete_appointment(reservation_id)` | In repo, to be confirmed by Krishna |

If the Knowledge Base is down, `investigate` continues with no guidelines. They help, but
they are not essential.

### To agree with Krishna

1. **Check the changes to your servers.** Reservations moved from SQLite to PostgreSQL,
   `read_admin_approval()` and `read_confirmed_assignment()` read the shared database, and
   Maintenance has the new tool `create_assignment`.
2. **Count new jobs.** `get_technician_workload` still counts the seed file, so a new booking does
   not change a technician's workload.
3. **Finish old bookings.** `get_active_reservation` returns a confirmed booking until
   `complete_appointment` closes it. The status endpoint must call it when a job is done, or a
   reopened complaint finds its old appointment and never gets a new one.

## 10. Build order

Each step leaves something that runs.

1. State, all nodes as stubs, all edges and `InMemorySaver`. Test every branch.
2. The LLM helper and `analyse`.
3. `schedule`, `approval` and `confirm`, using the existing servers.
4. `route`, `investigate` and `link_duplicate`.
5. `admin_review`, `close` and `follow_up`.
6. The PostgreSQL saver, then test a restart during a pause.

Left out of the first build: the emergency fast-path, voice input, parallel agents and
automatic reassignment of technicians.
