# FixFlow API

The API between the frontend and the agents. The full agreement is in
[docs/api-contract.md](../../docs/api-contract.md).

| Built | Not built yet |
| --- | --- |
| `POST /auth/login`, `GET /auth/me`, `GET /buildings`, `POST /complaints`, `GET /complaints`, `GET /complaints/{complaint_id}`, `PATCH /complaints/{complaint_id}/status`, `POST /complaints/{complaint_id}/photos`, photo links, `GET /approvals`, `POST /approvals/{approval_id}/decision`, `GET /technicians`, `GET /technicians/{technician_id}/slots`, `GET /complaints/{complaint_id}/trace`, `GET /audit-log` | Every other endpoint in the contract |

## Run it

Start the database and all four MCP servers (8000 to 8003) first, as in the [main README](../../README.md#getting-started). Set `AUTH_SECRET` and `TEST_PASSWORD` in `.env`. Then, from the repository root:

```bash
python -m backend.api.set_test_passwords     # once, after loading the database
python -m backend.api.main
```

Log in, then send the `access_token` from the answer with each request:

```bash
curl http://127.0.0.1:8080/api/v1/auth/login -H "Content-Type: application/json" \
  -d '{"email": "s01@example.test", "password": "your TEST_PASSWORD"}'
TOKEN=...
curl http://127.0.0.1:8080/api/v1/complaints -H "Authorization: Bearer $TOKEN" \
  -F "description=The tap keeps dripping" -F building_id=H02 -F room_number=214 -F photos=@tap.jpg
curl http://127.0.0.1:8080/api/v1/complaints -H "Authorization: Bearer $TOKEN"
curl http://127.0.0.1:8080/api/v1/complaints/CF-1201 -H "Authorization: Bearer $TOKEN"
```

The 200 seed complaints belong to no student, so a student's list is empty until they submit
something. Log in as `a01@example.test` to see all complaints as an admin.

## Login and roles

`POST /auth/login` checks the email and password and returns a token, which the browser sends with
every other request. All of it is in [auth.py](auth.py).

- **Passwords** are stored only as `scrypt` hashes, each with its own salt.
- **Tokens** are signed with `AUTH_SECRET` from `.env` and last 8 hours. They hold only the user ID.
  Changing `AUTH_SECRET` logs everyone out.
- **Roles** are read from the database for each request. A disabled account loses access at once.
- **Test accounts** are the synthetic students (`s01` to `s10`), technicians (`t01` to `t15`) and admins
  (`a01`, `a02`), all `@example.test`. They have no password until you run `set_test_passwords`.

There is no limit on wrong attempts yet. Add one before other people can reach the API.

`GET /approvals` and the decision route accept only admins.

## What happens to a new complaint

1. The API checks the form and the photos, then saves the complaint.
2. The student gets the answer at once, with stage `analysing`.
3. The graph runs in the background: `analyse`, `investigate`, `route` and `schedule`, or
   `link_duplicate` for a duplicate. The stage changes with each step.

| Stage afterwards | Meaning |
| --- | --- |
| `awaiting_approval` | A new problem. A slot is held for 15 minutes, but nothing is booked until an admin approves. |
| `done` | Booked, rejected, or a duplicate that is linked to the original. The student is told. |
| `needs_admin_review` | The AI was unsure. An admin fills in the answer or closes the complaint. |
| `failed` | An error, or a server that is still down after 3 tries. It cannot be retried yet. |

## Approving a complaint

Admins do this on the frontend's Approvals page. With `curl`, log in as `a01@example.test`, read the
queue and send a decision:

```bash
curl http://127.0.0.1:8080/api/v1/approvals -H "Authorization: Bearer $ADMIN_TOKEN"
curl http://127.0.0.1:8080/api/v1/approvals/APPROVAL_ID/decision -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" -d '{"action": "approve"}'
```

1. The API saves the decision in `approvals` and a `decision_made` row in `audit_log`, in one
   transaction. A second decision gets `already_decided`.
2. The answer `202` is sent, and the graph continues in the background.
3. The Scheduling server reads the saved approval itself and confirms the booking. The complaint
   becomes `assigned` and shows the appointment.

If the hold ran out, the same slot is held again. If someone else has taken it, a new proposal with a
`notice` appears in the queue.

## Doing the repair

The technician uses the frontend's "My jobs" page, or `PATCH /complaints/{complaint_id}/status`, to
start and finish a job. All of it is in [jobs.py](jobs.py).

1. Finishing first closes the booking with `complete_appointment`. If the next step fails, the
   technician can send the request again.
2. The complaint and its linked duplicates become `resolved`, in one transaction with the audit log.
3. The students are told in the background, with up to 3 tries. If all fail, it is only logged.

## Restarts

Each step of a run is saved in PostgreSQL, in the schema `langgraph`. When the API starts, waiting
runs keep waiting and interrupted ones continue. Repeating a step does not book, assign or tell
anyone twice. Only a run that stopped before its first step was saved becomes `failed`.

Run only one copy of the API. A second copy would continue the same runs again when it starts. Photo
links work only with the copy that made them.

## Audit log

Every graph step adds one row to `audit_log` when it ends: the complaint, the step, its result and
the time. All of it is in [audit.py](audit.py).

- **Once:** the row is written just before LangGraph saves the step. If the API stops in between, the
  step runs again with the same ID, and the second row is skipped.
- **Pauses:** `approval` and `admin_review` have two rows, `paused` and `resumed`.
- **No secrets:** only fields named in `step_result` are saved. For an error, only its type is saved.
- **Reading:** admins use `GET /audit-log`. `GET /complaints/{complaint_id}/trace` shows a student only
  the safe messages about their own complaint.

If a row cannot be saved, the step counts as failed. Tool calls are not logged yet.

## Photos

The API looks at the first bytes of each file, not at its name. Photos get random names and
are stored in `data/uploads/`, which Git ignores.

Before a photo is stored or sent to Gemini, the API turns it upright and saves it again from its
pixels only. This removes hidden data such as the place, the time and the phone model. The
original file is not kept. It also removes the colour profile, so colours can change slightly.
Anything visible in the picture, such as a face or a name plate, stays.

A damaged photo gets `photo_type`. A photo over 50 million pixels gets `photo_too_large`.

## Tests

```bash
TEST_DATABASE_URL=postgresql://fixflow:fixflow@127.0.0.1:5432/fixflow python -m unittest tests.test_api tests.test_approvals tests.test_audit
```

They create their own database and delete it afterwards. The LLM is faked.
