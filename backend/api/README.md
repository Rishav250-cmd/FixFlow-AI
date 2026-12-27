# FixFlow API

The API between the frontend and the agents. The full agreement is in
[docs/api-contract.md](../../docs/api-contract.md).

| Built | Not built yet |
| --- | --- |
| `GET /auth/me`, `GET /buildings`, `POST /complaints`, `GET /complaints`, `GET /complaints/{complaint_id}`, photo links | Login and every other endpoint in the contract |

## Run it

Start the database and all four MCP servers (8000 to 8003) first, as in the [main README](../../README.md#getting-started). Then, from the repository root:

```bash
FIXFLOW_DEV_USER=S01 python -m backend.api.main
```

```bash
curl http://127.0.0.1:8080/api/v1/complaints \
  -F "description=The tap keeps dripping" -F building_id=H02 -F room_number=214 -F photos=@tap.jpg
curl http://127.0.0.1:8080/api/v1/complaints
curl http://127.0.0.1:8080/api/v1/complaints/CF-1201
```

The 200 seed complaints belong to no student, so a student's list is empty until they submit
something. Use `FIXFLOW_DEV_USER=A01` to see all complaints as an admin.

## The temporary user

There is no login until Day 6. `FIXFLOW_DEV_USER` makes every request from this computer count
as that user, **without a password**. It is only for local development:

- It is off by default, and then every request gets `401 not_logged_in`.
- Requests from other computers are refused.
- The role is read from the database, so the access rules are the real ones.

All of it is in [dev_user.py](dev_user.py), which the real login will replace.

## What happens to a new complaint

1. The API checks the form and the photos, then saves the complaint.
2. The student gets the answer at once, with stage `analysing`.
3. The graph runs in the background: `analyse`, `investigate`, `route` and `schedule`, or
   `link_duplicate` for a duplicate. The stage changes with each step.

| Stage afterwards | Meaning |
| --- | --- |
| `awaiting_approval` | A new problem. A slot is held for 15 minutes, but nothing is booked. Admins cannot approve it yet. |
| `done` | A duplicate. It is linked to the original and the student is told. |
| `needs_admin_review` | The AI was unsure. Admins cannot answer this yet. |
| `failed` | An error, a server that is down, or the API stopped before the run ended. It cannot be retried yet. |

Run only one copy of the API. At start it marks unfinished and waiting runs as `failed`, because
they are kept in memory only. Photo links work only with the copy that made them.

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
TEST_DATABASE_URL=postgresql://fixflow:fixflow@127.0.0.1:5432/fixflow python -m unittest tests.test_api
```

They create their own database and delete it afterwards. The LLM is faked.
