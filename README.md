# HireMate — AI Job Application Assistant (multi-agent)

HireMate is a team of AI agents that helps you apply for jobs **honestly**. Upload your resume, add a job, and the agents:

1. **read your resume** into a structured profile,
2. **analyse the job** (pasted text or a company careers URL),
3. **match** the two with RAG and a **score computed in Python**, showing resume evidence for each matched skill,
4. **write a tailored cover letter** using only facts from your resume,
5. **fact-check** the letter for invented claims,
6. **pause for your approval** (human-in-the-loop: approve, edit, or send feedback),
7. **track** your applications on a status board,
8. optionally **read your Gmail (read-only)** and **suggest** status updates ("Applied → Interview") that change nothing until you click Accept.

Each person has their own **account** (email + password), and sees **only their own** resume, jobs, runs, applications and suggestions.

> HireMate **never submits an application** and **never sends, deletes or changes an email**. It only prepares material and makes suggestions; you decide.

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
        UI[Pages: login, dashboard, resume, jobs, run,<br/>applications, suggestions, settings]
    end
    subgraph API["FastAPI backend"]
        AUTH[Auth: argon2id + JWT cookie<br/>CSRF header, rate limit]
        R[REST endpoints<br/>UserData = per-user scope]
        SSE[SSE stream]
        HUB[RunHub - background threads]
        GM[Gmail check<br/>reader + Email Classifier<br/>+ code locks]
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
    UI -- "fetch / EventSource<br/>(httpOnly cookie)" --> AUTH --> R & SSE
    R --> HUB --> SUP
    R -- upload --> P[Resume Parser] & J[Job Analyzer]
    R --> GM
    GM -- "OAuth + GET only<br/>(gmail.readonly)" --> GG[(Google OAuth<br/>+ Gmail API)]
    P & J & M & W & RV & SUP & GM -. Groq with model fallback .-> G[(Groq LLMs)]
    M -. local .-> E[(fastembed<br/>bge-small)]
    R & T & HUB & GM --> DB[(MongoDB Atlas<br/>users, profiles, jobs, runs,<br/>applications, suggestions,<br/>gmail_connections, checkpoints)]
```

**Gmail suggestions (human-in-the-loop):**

```mermaid
flowchart LR
    A[Check Gmail now] --> Q[One narrow search:<br/>last 14 days, your tracked<br/>companies / domains]
    Q --> D{Seen this<br/>Gmail id?}
    D -- yes --> S1[skip]
    D -- no --> C{Code: about one of<br/>YOUR applications?}
    C -- no --> S2[skip, no AI call]
    C -- yes --> L[Email Classifier<br/>no tools, structured output,<br/>subject + snippet + 1500 chars]
    L --> K{decide: code locks<br/>exact quote? conf >= 0.7?<br/>matched app? forward move?}
    K -- no --> S3[nothing]
    K -- yes --> SG[Suggestion card]
    SG -- you click Accept --> U[Status changes<br/>history source: gmail]
    SG -- Dismiss --> X[hidden forever]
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
| **Accounts owned by the backend** | Email + password, hashed with **argon2id**. The session is a signed **JWT in an httpOnly, SameSite=Lax cookie** (Secure in production), never in localStorage. Each token carries a `token_version`, so **logout really revokes it** server-side (and a deleted account's token stops working). 5 failed logins per email + IP in 15 minutes gives a 429. |
| **CSRF defence in layers** | SameSite=Lax cookie + CORS only for the frontend origin (with credentials) + every state-changing request must send the custom header `X-HireMate-CSRF: 1`, which a form on another site can't add and a cross-site `fetch` can't send without a CORS preflight that fails. |
| **Ownership enforced in ONE place** | `UserData(user_id)` in `repository.py` is the only way endpoints reach profiles, jobs, runs, applications and suggestions; every query goes through `_q()`, which always adds `user_id`. Another user's item returns **404, not 403**, so its existence isn't revealed. Run ownership is checked in a FastAPI dependency, so it runs before an SSE stream starts. Every index starts with `user_id`. |
| **Gmail: read-only, suggest-never-decide** | Only `gmail.readonly` is requested (a token with any other scope is revoked and refused), and the reader can only make HTTP GETs. Emails are **untrusted data**: the Email Classifier has no tools and returns a fixed shape, and pure-code `decide()` throws its answer away unless the evidence is an **exact quote**, confidence ≥ 0.7, the application was **matched by code** and is yours, and the status moves forward. Even then it's only a suggestion until you click **Accept**. Stored: Gmail id, date, sender, subject, a 200-char snippet and the classification, never the body. The refresh token is **Fernet-encrypted**; OAuth uses `state` (hashed, single-use, 10 min, tied to you) + **PKCE**. |
| **"Prompt is advice, code is the lock."** | Prompts *ask* the model to be honest; code *enforces* it. The resume parser drops any skill, company, link or number not found in the PDF text. The reviewer flags numbers, links, and missing-skill claims that aren't in your resume, even if the LLM approves. Tips that tell you to claim a missing skill are removed. The supervisor can't skip the match, the review or your approval, allows at most 2 automatic rewrites and 3 feedback rounds, and has a 40-step loop guard that hands the letter to you instead of stopping without saving. A refused decision always comes back to you. |
| **Score computed in Python, not by the LLM** | `100 × (2·matched_required + 1·matched_nice) / (2·required + 1·nice)`. It's explainable, reproducible, and the formula is shown in the UI. The LLM only *verifies* "close" semantic matches, and its quoted evidence must really be in the retrieved resume chunks. |
| **Exact match first, then RAG** | If a skill word is literally in the resume, no AI call is needed. Otherwise the top-3 resume chunks (40 words with 10-word overlap, cosine similarity on local `bge-small` embeddings) go to the LLM to confirm. |
| **Human-in-the-loop with `interrupt()`** | The graph pauses, the MongoDB checkpointer saves the full state, and `Command(resume=...)` continues it, even after a server restart. |
| **Model fallback chain** | `gpt-oss-120b → gpt-oss-20b → qwen3.8-27b`. The chain moves to the next model on 429/5xx/network errors, malformed structured output, and empty answers. A wrong API key fails fast with a clear message. |
| **MongoDB (Atlas)** | Resumes, jobs and match results are nested, JSON-like documents that change shape as the project grows. They map 1:1 to Pydantic models with no ORM or migrations. The same database stores LangGraph checkpoints (`langgraph-checkpoint-mongodb`), and aggregation pipelines power the dashboard. |
| **Async API, sync graph** | FastAPI uses PyMongo's async client. `MongoDBSaver` is synchronous, so graph runs execute in a thread pool, and their events are streamed to the browser over **Server-Sent Events** (FastAPI's built-in `EventSourceResponse`). |
| **Responsible job data** | No scraping of LinkedIn, Naukri or Indeed (blocked in code). You paste text or a company careers URL. Pages that need JavaScript fall back to Groq `browser_search`, at most once per job, and the real source URLs are kept. |
| **Privacy** | Your data stays in your own MongoDB. Groq receives only what an agent needs (the writer gets structured facts, not the raw resume or contact details; the email classifier gets at most subject + snippet + 1500 characters of an email that code already matched to one of your applications). Logs contain counts, never resume text, emails, passwords, tokens, keys or the DB URI. Secrets are only in `backend/.env`. "Delete my account" removes all your data, including graph checkpoints, and revokes Gmail. |
| **Testable by design** | Every agent takes its model and embedder as parameters; Google and Gmail are swappable clients. 156 tests use fake models, a fake embedder, a fake Gmail and Google client and throwaway databases: no API calls, no cost, and they run in CI. |

## Tech stack

**Backend:** Python 3.10, FastAPI, LangGraph, langchain-groq, fastembed + numpy, pypdf, PyMongo (async), MongoDB Atlas, argon2-cffi, PyJWT, cryptography (Fernet), httpx (Google OAuth + Gmail API), pytest
**Frontend:** Next.js 16 (App Router), React 19, TypeScript (strict), Tailwind CSS 4 with design tokens (light + dark), Geist font (self-hosted), lucide-react icons, EventSource (SSE)

## Run it locally

Prerequisites: conda (or Python 3.10+), Node 20+, a free [MongoDB Atlas](https://www.mongodb.com/atlas) cluster, and a free [Groq API key](https://console.groq.com).

```bash
# 1. Backend
cd backend
conda activate test                 # or: python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                # then fill in .env (see below)
python -m scripts.check_db          # -> "Connected to MongoDB ..., indexes ready."
pytest -p no:anyio                  # -> 156 passed
uvicorn app.main:app --reload --port 8000   # API docs: http://localhost:8000/docs

# 2. Frontend (new terminal)
cd frontend
cp .env.local.example .env.local
npm install
npm run dev                         # http://localhost:3000  -> sign up
```

**`backend/.env`** (all variables are listed, without values, in [`backend/.env.example`](backend/.env.example)):

| Variable | Required | What |
|---|---|---|
| `GROQ_API_KEY` | yes | Groq key for all AI calls |
| `MONGODB_URI` | yes | Atlas connection string, e.g. `mongodb+srv://<user>:<password>@<cluster>.mongodb.net/hiremate`. Atlas is the only supported setup; a local MongoDB is refused on purpose |
| `JWT_SECRET` | yes | ≥ 32 characters; signs login cookies. `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `MONGODB_DB`, `GROQ_MODELS`, `JWT_EXPIRE_MINUTES`, `APP_ENV`, `FRONTEND_ORIGINS` | no | DB name, model order, session length (default 24 h), `production` = Secure cookie, CORS origins |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GMAIL_TOKEN_KEY` | only for Gmail | Set all three or none. Step by step: **[docs/GMAIL_SETUP.md](docs/GMAIL_SETUP.md)** |
| `GOOGLE_REDIRECT_URI`, `FRONTEND_URL` | no | Defaults `http://localhost:8000/api/gmail/callback`, `http://localhost:3000` |

> Open the app at `http://localhost:3000` with the API at `http://localhost:8000`. Don't mix `localhost` and `127.0.0.1`: the browser then treats them as different sites and the SameSite login cookie isn't sent.

**Upgrading from the single-user version?** Sign up, then give the old data (the `_id: "me"` profile and ownerless jobs, runs and applications) to your account:

```bash
python -m scripts.migrate_to_multiuser --email you@example.com          # dry run: only reports
python -m scripts.migrate_to_multiuser --email you@example.com --apply  # really moves it
```

### Command-line demos (no frontend needed)

```bash
cd backend
# --email picks the account (sign up in the web app first)
python -m scripts.cli --email you@example.com resume path/to/resume.pdf   # parse + save profile
python -m scripts.cli --email you@example.com job --file sample_jd.txt    # analyse + save job
python -m scripts.cli --email you@example.com match <job_id>              # RAG match + Python score
python -m scripts.agent --email you@example.com start <job_id>            # agent team; approve in terminal
python -m scripts.agent --email you@example.com resume <thread_id>        # continue after a restart
```

## API

All data endpoints need the login cookie (401 otherwise) and only ever see **your** data; someone else's id gives 404. Every `POST`/`PUT`/`PATCH`/`DELETE` must send `X-HireMate-CSRF: 1` (403 otherwise). Interactive docs: `http://localhost:8000/docs`.

| Method | Path | What |
|---|---|---|
| GET | `/api/health` | Public: can the API reach MongoDB |
| POST | `/api/auth/signup` | `{email, password}` (min 8 chars): create account + set cookie (409 if taken) |
| POST | `/api/auth/login` | `{email, password}`: set cookie (401 wrong, 429 after 5 failures) |
| POST | `/api/auth/logout` | Revoke all your tokens + clear cookie |
| GET | `/api/auth/me` | Who am I |
| DELETE | `/api/account` | `{password}`: delete your account and ALL your data, revoke Gmail |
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
| GET | `/api/stats` | Dashboard numbers (MongoDB aggregation, filtered by you) |
| GET | `/api/gmail/status` | `{configured, connected, email, connected_at, needs_reconnect}` |
| POST | `/api/gmail/connect` | Returns Google's consent URL (state + PKCE stored for you) |
| GET | `/api/gmail/callback` | Google redirects the browser here; checks state, stores the encrypted token |
| POST | `/api/gmail/disconnect` | Revoke at Google + delete the token |
| POST | `/api/gmail/check` | "Check Gmail now": creates suggestions only; returns counts |
| GET | `/api/suggestions`, `/api/suggestions/count` | Pending suggestions / badge count |
| POST | `/api/suggestions/{id}/accept` | The only way a suggestion changes a status (`source: "gmail"`); 409 if the status moved on |
| POST | `/api/suggestions/{id}/dismiss` | Hide forever |

## Project structure

```
backend/
  app/
    agents/        resume_parser, job_analyzer, matcher, writer, reviewer, supervisor, email_classifier
    auth.py        signup / login / logout / me, argon2id, JWT cookie, rate limit, current_user, user_data
    gmail_oauth.py Connect Gmail: OAuth state + PKCE, scope check, Fernet token, revoke
    gmail_reader.py read-only Gmail client (GET only) + message parsing
    email_suggestions.py  "Check Gmail now": search, dedupe, match, classify, decide, store
    graph.py       LangGraph StateGraph + interrupt() + Deps (dependency injection)
    runner.py      graph -> simple events (shared by CLI and API)
    run_hub.py     background runs + live event buffer for SSE
    main.py        FastAPI app (lifespan, CORS, CSRF header, endpoints, SSE)
    llm.py         Groq model factory with fallbacks
    rag.py         chunking, fastembed, cosine similarity
    db.py, repository.py, sync_store.py   MongoDB (UserData = per-user scope; sync for graph + checkpoints)
  scripts/         check_db, cli, agent, migrate_to_multiuser
  tests/           156 tests with fake models, fake Gmail/Google, throwaway databases
frontend/
  app/             pages (App Router): login, signup, dashboard, resume, jobs, runs, applications,
                   suggestions, settings; globals.css = design tokens (light + dark)
  components/      AppShell (sidebar + login gate + user menu), AuthForm, GmailCard, ui.tsx, agents, status, theme
  lib/types.ts     one TypeScript type per API response
  lib/api.ts       typed API client (cookie credentials + CSRF header)
  lib/auth.tsx     AuthProvider: who is logged in
docs/              LEARNING.md (phase-by-phase notes), GMAIL_SETUP.md, DEMO_SCRIPT.md, project-overview.html
```

## Limitations

- **Gmail in Testing mode:** up to 100 test users, and Google expires access **7 days** after consent, so you click Reconnect. `gmail.readonly` is a *restricted* scope: a public launch needs Google's app verification and a yearly third-party security assessment (see [docs/GMAIL_SETUP.md](docs/GMAIL_SETUP.md)).
- **Gmail check is manual** ("Check Gmail now"), at most 25 matching emails per check; no background job yet.
- **Matching is by company name / sender domain:** an email that names neither (for example from a recruiter's personal address) is not found; a company with a very common name can match unrelated mail (the AI and the code locks then usually say "other").
- **One API process:** agent runs, live SSE events and the "one Gmail check at a time" lock live in the API process's memory (the login rate limit is in MongoDB, so it is shared). Several instances would need a task queue and shared pub/sub.
- **Sessions:** a stolen cookie works until it expires (24 h) or you log out (which revokes it). There is no "log out other devices" button, email verification or password reset yet.
- **Text PDFs only** (no OCR); free-tier Groq can be busy for all models.

## Possible next steps

- Background Gmail checks (scheduled, per user) and Gmail push notifications instead of a button.
- Password reset and email verification; "log out everywhere".
- Job source behind `load_job_from_url()`: an official job API (for example Adzuna; check its current docs).
- Deploy: frontend on Vercel, backend on a container host (HTTPS, `APP_ENV=production`), Atlas with an IP access list.
