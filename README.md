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
- **Recurring-fault alerts:** for example, "Hostel B fans: 6 complaints in 30 days"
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
| LLM | Gemini or Groq (development), configurable |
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
│   ├── orchestrator/    LangGraph graph and the 5 agents
│   └── prompts/         Agent prompts, kept out of code
├── mcp_servers/
│   ├── complaint/
│   ├── directory/
│   ├── maintenance/
│   ├── scheduling/
│   ├── notification/
│   └── knowledge/
├── data/seed/           Synthetic campus data
├── docs/                Architecture diagrams and screenshots
├── .env.example
└── README.md
```

## Getting started

### Prerequisites

- Python 3.11 or later
- Node.js 20 or later
- PostgreSQL 15 or later with the pgvector extension (or a Supabase project)
- An API key for your LLM provider

### 1. Clone the repository

```bash
git clone https://github.com/<your-org>/fixflow.git
cd fixflow
```

### 2. Set up the backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example ../.env       # then fill in your values
```

### 3. Create the database and load sample data

```bash
python -m scripts.init_db
python -m scripts.seed           # 10 hostels, 6 departments, 15 technicians, 200 past complaints
```

### 4. Start the MCP servers

```bash
python -m mcp_servers.run_all
```

### 5. Start the API server

```bash
uvicorn api.main:app --reload --port 8000
```

API docs are then available at `http://localhost:8000/docs`.

### 6. Start the frontend

```bash
cd ../frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

### Test logins (sample data)

| Role | Email | Password |
| --- | --- | --- |
| Student | `student@fixflow.test` | set in `data/seed` |
| Technician | `tech@fixflow.test` | set in `data/seed` |
| Admin | `admin@fixflow.test` | set in `data/seed` |

## Environment variables

| Variable | Description |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string |
| `LLM_PROVIDER` | `gemini`, `groq` or another supported provider |
| `LLM_API_KEY` | API key for the LLM provider |
| `EMAIL_API_KEY` | Resend API key, or SMTP settings below |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` | Optional, if using SMTP |
| `JWT_SECRET` | Secret used to sign login tokens |
| `FRONTEND_URL` | Allowed origin for the API |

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
- **Audit log:** every agent action and MCP tool call is recorded
- **Synthetic data:** FixFlow is built and tested with sample records, not real student data

## Testing

```bash
# Backend and agent tests
cd backend
pytest

# Frontend tests
cd ../frontend
npm test
```

The agent test set has 30 sample complaints with expected categories. The target is at least 25 of 30 classified correctly.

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
