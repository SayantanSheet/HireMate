# HireMate — AI Job Application Assistant (multi-agent)

HireMate is a team of AI agents that helps you apply for jobs **honestly**. Upload your resume, add a job, and the agents:

1. **read your resume** into a structured profile,
2. **analyse the job** (pasted text or a company careers URL),
3. **match** the two with RAG and a **score computed in Python**, showing resume evidence for each matched skill,
4. **write a tailored cover letter** using only facts from your resume,
5. **fact-check** the letter for invented claims,
6. **pause for your approval** (human-in-the-loop: approve, edit, or send feedback),
7. **track** your applications on a status board.

> HireMate **never submits an application**. It only prepares material; you apply yourself.

## Screenshots

All screenshots use a **fictional** demo candidate (Sam Rivera) and made-up companies. Light and dark mode follow the system setting, with a toggle in the sidebar.

| | Light | Dark |
|---|---|---|
| **Dashboard** | ![Dashboard, light](docs/screenshots/dashboard-desktop-light.png) | ![Dashboard, dark](docs/screenshots/dashboard-desktop-dark.png) |
| **Job match** | ![Job detail, light](docs/screenshots/job-detail-desktop-light.png) | ![Job detail, dark](docs/screenshots/job-detail-desktop-dark.png) |
| **Agent run** (approval) | ![Agent run, light](docs/screenshots/agent-run-desktop-light.png) | ![Agent run, dark](docs/screenshots/agent-run-desktop-dark.png) |
| **Applications** board | ![Applications, light](docs/screenshots/applications-desktop-light.png) | ![Applications, dark](docs/screenshots/applications-desktop-dark.png) |

<details>
<summary>More: resume, jobs, the letter drawer, and phone screens</summary>

| Resume | Jobs | Letter drawer |
|---|---|---|
| ![Resume](docs/screenshots/resume-desktop-light.png) | ![Jobs](docs/screenshots/jobs-desktop-light.png) | ![Letter drawer](docs/screenshots/applications-drawer-desktop-light.png) |

| Dashboard (phone) | Job match (phone) | Agent run (phone) | Board (phone) |
|---|---|---|---|
| ![](docs/screenshots/dashboard-phone-light.png) | ![](docs/screenshots/job-detail-phone-dark.png) | ![](docs/screenshots/agent-run-phone-light.png) | ![](docs/screenshots/applications-phone-dark.png) |

The redesign's starting point is kept in [`docs/screenshots/before/`](docs/screenshots/before/).
</details>

---

## Architecture

```mermaid
flowchart LR
    subgraph Browser["Next.js frontend (TypeScript)"]
        UI[Pages: dashboard, resume, jobs, run, applications]
    end
    subgraph API["FastAPI backend"]
        R[REST endpoints]
        SSE[SSE stream]
        HUB[RunHub - background threads]
    end
    subgraph Agents["LangGraph (supervisor pattern)"]
        SUP{Supervisor<br/>+ code locks}
        M[Matcher<br/>RAG + Python score]
        W[Writer]
        RV[Reviewer<br/>code checks + LLM]
        H[[Human approval<br/>interrupt]]
        T[Tracker]
        SUP --> M --> SUP
        SUP --> W --> SUP
        SUP --> RV --> SUP
        SUP --> H --> SUP
        SUP --> T --> SUP
    end
    UI -- fetch / EventSource --> R & SSE
    R --> HUB --> SUP
    R -- upload --> P[Resume Parser] & J[Job Analyzer]
    P & J & M & W & RV & SUP -. Groq with model fallback .-> G[(Groq LLMs)]
    M -. local .-> E[(fastembed<br/>bge-small)]
    R & T & HUB --> DB[(MongoDB<br/>profiles, jobs, runs,<br/>applications, checkpoints)]
```

**Agent loop:**

```mermaid
stateDiagram-v2
    [*] --> Supervisor
    Supervisor --> Matcher: no match yet
    Supervisor --> Writer: match ready / reviewer problems / your feedback
    Supervisor --> Reviewer: new draft
    Supervisor --> Human: reviewer approved, or rewrite limit reached
    Human --> Supervisor: approve / edit / feedback
    Supervisor --> Tracker: you approved
    Supervisor --> [*]: application saved
    Matcher --> Supervisor
    Writer --> Supervisor
    Reviewer --> Supervisor
    Tracker --> Supervisor
```

## Design decisions

| Decision | Why |
|---|---|
| **"Prompt is advice, code is the lock."** | Prompts *ask* the model to be honest; code *enforces* it. The resume parser drops any skill, company, link or number not found in the PDF text. The reviewer flags numbers, links, and missing-skill claims that aren't in your resume, even if the LLM approves. Tips that tell you to claim a missing skill are removed. The supervisor can't skip the match, the review or your approval, allows at most 2 automatic rewrites and 3 feedback rounds, and has a 40-step loop guard that hands the letter to you instead of stopping without saving. A refused decision always comes back to you. |
| **Score computed in Python, not by the LLM** | `100 × (2·matched_required + 1·matched_nice) / (2·required + 1·nice)`. It's explainable, reproducible, and the formula is shown in the UI. The LLM only *verifies* "close" semantic matches, and its quoted evidence must really be in the retrieved resume chunks. |
| **Exact match first, then RAG** | If a skill word is literally in the resume, no AI call is needed. Otherwise the top-3 resume chunks (40 words with 10-word overlap, cosine similarity on local `bge-small` embeddings) go to the LLM to confirm. |
| **Human-in-the-loop with `interrupt()`** | The graph pauses, the MongoDB checkpointer saves the full state, and `Command(resume=...)` continues it, even after a server restart. |
| **Model fallback chain** | `gpt-oss-120b → gpt-oss-20b → qwen3.8-27b`. The chain moves to the next model on 429/5xx/network errors, malformed structured output, and empty answers. A wrong API key fails fast with a clear message. |
| **MongoDB** | Resumes, jobs and match results are nested, JSON-like documents that change shape as the project grows. They map 1:1 to Pydantic models with no ORM or migrations. The same database stores LangGraph checkpoints (`langgraph-checkpoint-mongodb`), and aggregation pipelines power the dashboard. |
| **Async API, sync graph** | FastAPI uses PyMongo's async client. `MongoDBSaver` is synchronous, so graph runs execute in a thread pool, and their events are streamed to the browser over **Server-Sent Events** (FastAPI's built-in `EventSourceResponse`). |
| **Responsible job data** | No scraping of LinkedIn, Naukri or Indeed (blocked in code). You paste text or a company careers URL. Pages that need JavaScript fall back to Groq `browser_search`, at most once per job, and the real source URLs are kept. |
| **Privacy** | Your data stays in your own MongoDB. Groq receives only what an agent needs (the writer gets structured facts, not the raw resume or contact details). Logs contain counts, never resume text, keys or the DB URI. Secrets are only in `backend/.env`. |
| **Testable by design** | Every agent takes its model and embedder as parameters. 62 tests use fake models, a fake embedder and throwaway databases: no API calls, no cost, and they run in CI. |

## Tech stack

**Backend:** Python 3.10, FastAPI, LangGraph, langchain-groq, fastembed + numpy, pypdf, PyMongo (async), MongoDB, pytest
**Frontend:** Next.js 16 (App Router), React 19, TypeScript (strict), Tailwind CSS 4 with design tokens (light + dark), Geist font (self-hosted), lucide-react icons, EventSource (SSE)

## Run it locally

Prerequisites: conda (or Python 3.10+), Node 20+, Docker, and a free [Groq API key](https://console.groq.com).

```bash
# 1. Database (bound to localhost only)
docker run -d --name hiremate-mongo -p 127.0.0.1:27017:27017 \
  -v hiremate-mongo:/data/db mongodb/mongodb-community-server:latest

# 2. Backend
cd backend
conda activate test                 # or: python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                # then put your GROQ_API_KEY in .env
python -m scripts.check_db          # -> "Connected to MongoDB ..., indexes ready."
pytest -p no:anyio                  # -> 62 passed
uvicorn app.main:app --reload --port 8000   # API docs: http://localhost:8000/docs

# 3. Frontend (new terminal)
cd frontend
cp .env.local.example .env.local
npm install
npm run dev                         # http://localhost:3000
```

### Command-line demos (no frontend needed)

```bash
cd backend
python -m scripts.cli resume path/to/resume.pdf      # parse + save profile
python -m scripts.cli job --file sample_jd.txt       # analyse + save job (prints job id)
python -m scripts.cli match <job_id>                 # RAG match + Python score
python -m scripts.agent start <job_id>               # full agent team; approve in terminal
python -m scripts.agent resume <thread_id>           # continue after quitting / restarting
```

## API

| Method | Path | What |
|---|---|---|
| POST | `/api/resume` | Upload a PDF, parse it, save the profile |
| GET / PUT | `/api/resume` | Read / correct the profile |
| POST | `/api/jobs` | `{text}` or `{url}`: analyse, save, auto-match |
| GET | `/api/jobs`, `/api/jobs/{id}` | List (with score) / detail |
| POST | `/api/jobs/{id}/match` | Recompute the match |
| POST | `/api/jobs/{id}/run` | Start the agent graph and return `thread_id` |
| GET | `/api/runs/{thread_id}/stream` | SSE: live agent steps |
| GET | `/api/runs/{thread_id}` | State: match, letter, review, waiting_for_human |
| POST | `/api/runs/{thread_id}/decision` | `{action: approve \| edit \| feedback, text?}` |
| POST | `/api/runs/{thread_id}/retry` | Continue a failed run from its last checkpoint |
| GET | `/api/applications` | Tracked applications |
| PATCH | `/api/applications/{id}` | `{status: ready \| applied \| interview \| rejected \| offer}` |
| GET | `/api/stats` | Dashboard numbers (MongoDB aggregation) |

## Project structure

```
backend/
  app/
    agents/        resume_parser, job_analyzer, matcher, writer, reviewer, supervisor
    graph.py       LangGraph StateGraph + interrupt() + Deps (dependency injection)
    runner.py      graph -> simple events (shared by CLI and API)
    run_hub.py     background runs + live event buffer for SSE
    main.py        FastAPI app (lifespan, CORS, endpoints, SSE)
    llm.py         Groq model factory with fallbacks
    rag.py         chunking, fastembed, cosine similarity
    db.py, repository.py, sync_store.py   MongoDB (async for API, sync for graph + checkpoints)
  scripts/         check_db, cli, agent
  tests/           62 tests with fake models
frontend/
  app/             pages (App Router); globals.css = design tokens (light + dark)
  components/      AppShell (sidebar), ui.tsx (design-system components), agents, status, theme
  lib/types.ts     one TypeScript type per API response
  lib/api.ts       typed API client
docs/              LEARNING.md (phase-by-phase notes), DEMO_SCRIPT.md, project-overview.html, screenshots/
```

## Possible next steps

- Job source behind `load_job_from_url()`: add an official job API (for example Adzuna, which has a free key and covers India; check its current docs).
- Deploy: frontend on Vercel, backend on any free container host, database on MongoDB Atlas free tier (strong password, IP access list).
