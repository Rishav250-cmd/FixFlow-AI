# FixFlow

**From complaint to fix, without the follow-ups.**

FixFlow is an AI-powered campus maintenance and grievance platform. Students report a problem in their own words, by text, photo or voice. A team of AI agents then understands it, finds duplicates, routes it to the right department, books a technician and follows up until it is fixed. Students no longer have to chase anyone, and nothing goes out without human approval.

Built with **LangGraph** for the agents and the **Model Context Protocol (MCP)** for every campus service.

---

## Table of contents

- [The problem](#the-problem)
- [How FixFlow solves it](#how-fixflow-solves-it)
- [Features](#features)
- [Architecture](#architecture)
- [The agents](#the-agents)
- [The MCP servers](#the-mcp-servers)
- [Tech stack](#tech-stack)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Environment variables](#environment-variables)
- [Using FixFlow](#using-fixflow)
- [Safety and privacy](#safety-and-privacy)
- [Testing](#testing)
- [Roadmap](#roadmap)
- [Team](#team)
- [License](#license)

---

## The problem

Students regularly face maintenance issues on campus:

- Broken fans, lights and electrical sockets
- Water leakage and plumbing faults
- Wi-Fi and internet outages
- Unclean washrooms and classrooms
- Damaged furniture and infrastructure
- Malfunctioning laboratory equipment

Reporting them means finding the right authority, following up repeatedly and waiting without updates. Staff track and assign complaints by hand. Repairs get delayed, the same issue is reported many times, and recurring faults go unnoticed.

## How FixFlow solves it

| Today | With FixFlow |
| --- | --- |
| Complaint forms only record the issue | Agents act on it, end to end |
| Chatbots only answer questions | Agents coordinate the real workflow |
| The student has to follow up | FixFlow detects delays and escalates on its own |
| Every ticket is isolated | Duplicates are merged and recurring faults are flagged |

A student can simply write or say:

> "My hostel room fan is not working properly and makes a loud noise."

FixFlow takes it from there.

## Features

### Core

- **Multimodal reporting:** text, photo and voice complaints, in English, Hindi or Hinglish
- **Automatic classification:** category, location and severity extracted by AI
- **Duplicate detection:** similar reports are linked, and students can tap "Me too"
- **Intelligent routing:** each complaint goes to the responsible department with a priority
- **Technician scheduling:** matches technician availability with the student's free time
- **Human approval:** an admin approves every assignment before anyone is notified
- **Live status tracking:** students see every step the agents take
- **Automated follow-ups:** reminders and escalation when a deadline is missed
- **Recurring-fault alerts:** for example, "Chandrashekhar Azad fans: 6 complaints in 30 days"
- **Admin dashboard:** open complaints, approvals, resolution times and department performance
- **Audit log:** every agent action is recorded

### Extras

- Emergency fast-path for sparks, flooding or gas leaks
- Resolution deadlines by severity, with countdowns
- Student feedback, rating and reopen
- Before-and-after photo check of the repair
- Weekly AI report for administrators
- Anonymous complaints for sensitive issues

## Architecture

```mermaid
flowchart TD
    S[Student app] --> API
    T[Technician view] --> API
    A[Admin dashboard] --> API
    API[API server - FastAPI<br/>login, roles, intake, approvals, audit log] --> O

    subgraph O[LangGraph orchestrator]
        direction LR
        A1[Complaint analysis] --> A2[Investigation] --> A3[Routing] --> A4[Scheduling] --> A5[Follow-up]
    end

    LLM[LLM provider<br/>text, vision, speech] -.-> O
    O -->|MCP tool calls| M

    subgraph M[MCP servers]
        M1[Complaint]
        M2[Campus Directory]
        M3[Maintenance]
        M4[Scheduling]
        M5[Notification]
        M6[Knowledge Base]
    end

    M --> DB[(PostgreSQL + pgvector)]
    M5 --> E[Email and in-app alerts]
```

The apps talk only to the API server. The orchestrator passes each complaint through the agents. The agents reach campus data only through MCP tool calls, never the database directly.

### Complaint lifecycle

1. **Registration:** the AI extracts category, location and severity
2. **Investigation:** it checks past and similar complaints
3. **Routing:** it picks the responsible department and sets the priority
4. **Scheduling:** it checks technician availability and prepares an assignment
5. **Approval:** the graph pauses until an admin approves; then the technician and student are notified
6. **Follow-up:** it tracks progress, escalates delays and closes the loop with the student

## The agents

A LangGraph orchestrator coordinates five specialised agents that share one state.

| Agent | Responsibility | MCP servers used |
| --- | --- | --- |
| Complaint Analysis | Understands and classifies the complaint | Complaint |
| Investigation | Finds previous and similar complaints | Complaint, Knowledge Base |
| Routing | Picks the responsible department and priority | Campus Directory |
| Scheduling | Finds a suitable technician and time slot | Maintenance, Scheduling |
| Follow-up | Monitors progress and escalates delays | Complaint, Notification |

## The MCP servers

Each campus service is an independent MCP server whose tools the agents discover and call.

| MCP server | Purpose |
| --- | --- |
| Complaint | Register, retrieve and track complaints |
| Campus Directory | Hostel, room and department information |
| Maintenance | Technicians and maintenance assignments |
| Scheduling | Technician availability and repair slots |
| Notification | Emails and in-app notifications |
| Knowledge Base | Campus policies and maintenance guidelines |

## Tech stack

| Layer | Technology |
| --- | --- |
| Agents and orchestration | LangGraph, LangChain MCP adapters |
| MCP servers | Python MCP SDK (FastMCP) |
| LLM | Gemini, through `langchain-google-genai` |
| Voice | Browser Web Speech API or Whisper |
| API server | FastAPI |
| Database | PostgreSQL with pgvector (Supabase) |
| Frontend | React, Vite, Tailwind CSS |
| Notifications | Resend or Gmail SMTP |
| Hosting | Vercel (frontend), Render or Railway (backend) |

## Project structure

```
fixflow/
├── frontend/            React app: student, technician and admin views
├── backend/
│   ├── api/             FastAPI routes, login, approvals
│   ├── agents/          The agents and their helpers
│   ├── orchestrator/    LangGraph graph and its shared state
│   └── prompts/         Agent prompts, kept out of code
├── mcp_servers/
│   ├── complaint/
│   ├── directory/
│   ├── maintenance/
│   ├── scheduling/
│   ├── notification/
│   └── knowledge/
├── data/
│   ├── seed/            Synthetic campus data
│   └── evaluation/      30 labelled complaints for checking the AI
├── docs/                Architecture diagrams and screenshots
├── playground/          Demo agents and the live AI check
├── tests/               Python tests
├── docker-compose.yml   Local PostgreSQL database
├── requirements.txt
├── .env.example
└── README.md
```

## Getting started

A complaint now runs from the student's form to a confirmed booking, with an admin's approval in between. Admins approve on the Approvals page, and technicians start and finish their jobs. Every graph step is in the audit log, which admins can read through the API. The audit log page, the notification endpoints and the dashboard are not built yet.

### Prerequisites

- Python 3.11 or later
- Node.js 20.19 or later in the 20.x line, or 22.12 or later
- A Gemini API key from Google AI Studio, for running the agents live and for the Complaint server
- Docker, only for the local database

### 1. Clone the repository

```bash
git clone https://github.com/Rishav250-cmd/FixFlow-AI.git
cd FixFlow-AI
```

### 2. Set up Python

Run every Python command from the repository root.

```bash
python3 -m venv .venv
source .venv/bin/activate        # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then fill in the empty values and check DATABASE_URL
```

### 3. Run the demo agents

```bash
python playground/hello_agent.py
python playground/krishna_agent.py
python playground/soumya_agent.py
```

Each agent starts its own MCP server and prints every tool call. See [playground/README.md](playground/README.md).

### 4. Start the MCP servers

The servers share one database. Start it and load the sample data once:

```bash
docker compose up -d --wait
python -m mcp_servers.complaint.load_database
```

Then run each server in its own terminal:

```bash
python -m mcp_servers.maintenance.server     # http://127.0.0.1:8000/mcp
python -m mcp_servers.scheduling.server      # http://127.0.0.1:8001/mcp
python -m mcp_servers.notification.server    # http://127.0.0.1:8002/mcp
python -m mcp_servers.complaint.server       # http://127.0.0.1:8003/mcp
```

The Campus Directory server runs over stdio, so the agents that use it start it themselves. See [mcp_servers/directory/README.md](mcp_servers/directory/README.md).

### 5. Start the API

The API needs the database, all four MCP servers, and `AUTH_SECRET` and `TEST_PASSWORD` in `.env`. Give the synthetic accounts their password once, then start the API:

```bash
python -m backend.api.set_test_passwords
python -m backend.api.main     # http://127.0.0.1:8080/api/v1
```

Log in with your `TEST_PASSWORD` and one of these emails: `s01@example.test` to `s10@example.test` (students), `t01@example.test` to `t15@example.test` (technicians), `a01@example.test` or `a02@example.test` (admins).

See [backend/api/README.md](backend/api/README.md) for examples and limits.

### 6. Start the follow-up worker

It sends a reminder after the appointment and an escalation after the deadline. It needs the database and the Complaint and Notification servers:

```bash
python -m backend.jobs.follow_up     # add --demo for made-up cases
```

See [backend/agents/FOLLOW_UP.md](backend/agents/FOLLOW_UP.md).

### 7. Start the frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Students can report a problem, see their complaints and open one. Admins can approve, change or reject a proposal on the Approvals page. Technicians can start a job, add a photo and mark it as done. Without an API address, the pages run in demo mode: there is no login, they use made-up answers from `src/mockApi.js` and send nothing. To use the real API from step 5, set its address in `frontend/.env.local` and restart the frontend:

```
VITE_API_URL=http://localhost:8080/api/v1
```

Open the frontend at `http://localhost:5173`, not `127.0.0.1`, because the API allows only that address (CORS).

## Environment variables

| Variable | Description |
| --- | --- |
| `LLM_PROVIDER` | `gemini` |
| `GOOGLE_API_KEY` | Gemini API key |
| `GEMINI_MODEL` | The Gemini model for the agents, `gemini-3.5-flash-lite` in `.env.example`. If it is empty, the code uses `gemini-3.8-flash`. |
| `DATABASE_URL` | PostgreSQL database with pgvector, used by the API, the follow-up worker and all four MCP servers above. The API also keeps paused graph runs there. |
| `AUTH_SECRET` | Signs the login tokens. At least 32 random characters. The API does not start without it. |
| `TEST_PASSWORD` | The password for all synthetic accounts, used by `backend.api.set_test_passwords` |
| `FIXFLOW_PHOTO_DIR` | Optional. Where the API stores photos. The default is `data/uploads/`, which Git ignores. |
| `VITE_API_URL` | Optional, in `frontend/.env.local`. The API's address. Without it, the frontend uses mock data. |

The email variables will be added to `.env.example` with the features that need them.

Never commit your `.env` file.

## Using FixFlow

**Students**
1. Describe the problem by typing or speaking, and add photos if useful
2. Confirm the location (pre-filled from your profile) and when a technician can come
3. Submit, then watch each agent step on your complaint page
4. Confirm the fix, rate it, or reopen it

**Admins**
1. Review the approval queue: each assignment comes with the AI's reasoning
2. Approve, change the technician or reject
3. Watch recurring-fault alerts and department performance on the dashboard

**Technicians**
1. See assigned jobs and time slots
2. Mark a job done and upload an "after" photo

## Safety and privacy

- **Human approval:** assignments and notifications go out only after an admin approves
- **Access control:** students see only their own complaints; staff see what their role needs
- **Audit log:** every graph step and admin decision is recorded
- **Synthetic data:** FixFlow is built and tested with sample records, not real student data. Hostel names and room counts come from the MNNIT website; room number formats are a project assumption. See [data/seed/README.md](data/seed/README.md).

## Testing

```bash
# Python tests, from the repository root
python -m unittest discover -s tests -v

# Frontend tests and build check
cd frontend
npm test
npm run build
```

The tests need no API key. The database, Scheduling, Maintenance, approval, follow-up worker and API tests are skipped unless you set `TEST_DATABASE_URL`, see [mcp_servers/complaint/README.md](mcp_servers/complaint/README.md).

### Live check of the Complaint Analysis agent

```bash
python -m playground.analysis_check
```

This sends the 30 labelled complaints in `data/evaluation/analysis_samples.json` to Gemini and needs an API key. The target is at least 25 of 30 categories correct.

On 27 December 2026, `gemini-3.5-flash-lite` got 30 of 30 categories and 30 of 30 emergency flags right in one run. The team has not reviewed the expected answers yet.

If `GEMINI_MODEL` is empty, the code uses `gemini-3.8-flash`. It allowed only 20 free requests per day, so the full check does not fit in one day on it.

## Roadmap

- [ ] Telegram bot for filing complaints
- [ ] Campus heatmap of open issues
- [ ] Predictive maintenance from complaint history
- [ ] Technician workload balancing
- [ ] Mobile app

## Team

| Name | Role |
| --- | --- |
| Rishav Dev | Team lead: LangGraph orchestrator, agents and MCP servers |
| Krishna Gupta | Agents, MCP servers and frontend |
| Soumya Singh | Routing agent, MCP servers and data |

## License

This project is released under the MIT License. See `LICENSE` for details.
