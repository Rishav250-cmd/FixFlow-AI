# FixFlow API

The API between the frontend and the agents. The full agreement is in
[docs/api-contract.md](../../docs/api-contract.md).

| Built | Not built yet |
| --- | --- |
| `POST /auth/login`, `GET /auth/me`, `GET /buildings`, `POST /complaints`, `GET /complaints`, `GET /complaints/{complaint_id}`, photo links, `GET /approvals` | Saving an approval decision and every other endpoint in the contract |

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

`GET /approvals` and the decision route accept only admins. The graph does not save its pauses in
the `approvals` table yet, so the queue is empty, and a decision answers `wrong_state`.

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
