# HireMate

[![CI](https://github.com/SayantanSheet/HireMate/actions/workflows/ci.yml/badge.svg)](https://github.com/SayantanSheet/HireMate/actions/workflows/ci.yml)

HireMate is a team of AI agents that helps you apply for jobs honestly. It reads your resume, analyses a job, scores the fit, and writes a tailored cover letter using only facts from your resume. You approve everything. **It never applies for you and never sends, deletes or changes an email.**

## Features

**Resume & jobs**
- Upload a PDF resume and get a structured, editable profile.
- Add a job by pasting its description or a company careers URL (LinkedIn, Naukri and Indeed are blocked; no scraping).

**Matching & score**
- See every required and nice-to-have skill as matched or missing, with a quote from your resume as evidence.
- Get a match score computed in Python, with the formula shown in the UI.

**AI cover letter team**
- A Writer drafts a cover letter from your resume facts only.
- A Reviewer fact-checks it and sends it back for at most 2 automatic rewrites.
- Watch every agent step live in a timeline (Server-Sent Events).

**Human approval & tracking**
- The run pauses for you: approve, edit the letter, or send feedback to the Writer.
- A paused run survives a server restart and can be continued later.
- Track applications on a board: Ready to apply, Applied, Interview, Rejected, Offer.
- Dashboard numbers come from MongoDB aggregations.

**Accounts**
- Sign up and log in with email + password; each person sees only their own data.
- "Delete my account" removes all your data and revokes Gmail.

**Gmail suggestions**
- Optionally connect Gmail read-only.
- "Check Gmail now" suggests status updates such as "Applied → Interview".
- Nothing changes until you click Accept; Dismiss hides a suggestion for good.

**Safety**
- Code removes any skill, company, link or number the AI returns that isn't in your resume.
- Emails are treated as untrusted data: suggestions need an exact quote and a matched application.
- Light and dark mode, no secrets in logs, every test runs without API calls.

## How it works: AI, models & algorithms

- **Agents and their jobs**
  - **Resume Parser**: PDF text → structured profile.
  - **Job Analyzer**: job text or URL → title, company, required and nice-to-have skills.
  - **Matcher**: finds resume evidence for each skill and computes the score.
  - **Writer**: drafts the cover letter from structured resume facts.
  - **Reviewer**: code checks plus an LLM fact-check of the letter.
  - **Supervisor**: decides which agent runs next.
  - **Human approval**: pauses the graph for your decision.
  - **Tracker**: saves the approved application.
  - **Email Classifier**: reads an email that code matched to one of your applications and proposes a status.
- **LLMs:** Groq `gpt-oss-120b` → `gpt-oss-20b` → `qwen3.8-27b` fallback chain (on rate limits, server errors, bad structured output or empty answers).
- **Embeddings:** `BAAI/bge-small-en-v1.5` via fastembed, running locally on the CPU.
- **RAG matching:** exact whole-word match first; otherwise the resume is split into 40-word chunks with a 10-word overlap, chunks with cosine similarity ≥ 0.62 are kept, the top 3 go to the LLM, and the LLM must quote evidence that code checks is really in those chunks.
- **Score (computed in Python, not by the LLM):** `100 × (2·matched_required + 1·matched_nice) / (2·required + 1·nice)`.
- **Orchestration:** a LangGraph supervisor pattern with code locks ("prompt is advice, code is the lock": the supervisor can't skip the match, the review or your approval). Human-in-the-loop uses `interrupt()` with a MongoDB checkpointer.
- **Security:** argon2id password hashes, JWT in an httpOnly cookie, a CSRF header on every change, per-user data scoping, Gmail read-only OAuth with PKCE, and a Fernet-encrypted refresh token.

## Tech stack

**Backend:** Python 3.10, FastAPI, LangGraph, langchain-groq, fastembed, PyMongo (async), MongoDB Atlas, argon2-cffi, PyJWT, cryptography, httpx, pytest.
**Frontend:** Next.js 16, React 19, TypeScript (strict), Tailwind CSS 4, lucide-react, EventSource (SSE).

## Run it locally

Prerequisites: conda (or Python 3.10+), Node 20+, a free [MongoDB Atlas](https://www.mongodb.com/atlas) cluster and a free [Groq API key](https://console.groq.com).

```bash
# Backend
cd backend
conda create -n hiremate python=3.10 && conda activate hiremate
pip install -r requirements.txt
cp .env.example .env                # fill in the values (table below)
python -m scripts.check_db          # -> "Connected to MongoDB ..., indexes ready."
pytest -p no:anyio                  # -> 156 tests pass
uvicorn app.main:app --reload --port 8000

# Frontend (new terminal)
cd frontend
cp .env.local.example .env.local
npm install
npm run dev                         # open http://localhost:3000 and sign up
```

Use `localhost` for both the app and the API (not `127.0.0.1`), or the login cookie isn't sent.

**`backend/.env`** (all names are listed in [`backend/.env.example`](backend/.env.example)):

| Variable | Required | What |
|---|---|---|
| `GROQ_API_KEY` | yes | Groq key for all AI calls |
| `MONGODB_URI` | yes | Atlas connection string, e.g. `mongodb+srv://<user>:<password>@<cluster>.mongodb.net/hiremate` (a local MongoDB is refused) |
| `JWT_SECRET` | yes | ≥ 32 characters; signs login cookies. `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `MONGODB_DB`, `GROQ_MODELS`, `JWT_EXPIRE_MINUTES`, `APP_ENV`, `FRONTEND_ORIGINS` | no | DB name, model order, session length (default 24 h), `production` = Secure cookie, CORS origins |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GMAIL_TOKEN_KEY` | only for Gmail | Set all three or none. Step by step: [docs/GMAIL_SETUP.md](docs/GMAIL_SETUP.md) |
| `GOOGLE_REDIRECT_URI`, `FRONTEND_URL` | no | Defaults `http://localhost:8000/api/gmail/callback`, `http://localhost:3000` |

## Deploy (Render)

[`render.yaml`](render.yaml) creates two web services: `hiremate-api` (FastAPI) and `hiremate-web` (Next.js).

1. Render → New → Blueprint → pick this repo. Enter `GROQ_API_KEY`, `MONGODB_URI` and, for `BACKEND_URL`, the API's URL (`https://hiremate-api.onrender.com`, or the name Render gave it).
2. MongoDB Atlas → Network Access → allow `0.0.0.0/0` (Render's free plan has no fixed IP).
3. If the API's URL differs from what you entered, fix `BACKEND_URL` on `hiremate-web` and redeploy it (it is read at build time).

The browser only talks to `hiremate-web`, which forwards `/api/*` to the API, so the `SameSite=Lax` login cookie stays first-party. Free instances sleep after ~15 minutes idle (first request then takes about a minute) and have 512 MB of memory.

## Limitations

- **Gmail in Google's Testing mode:** at most 100 test users, and access expires 7 days after consent (click Reconnect). A public launch needs Google's verification for the restricted `gmail.readonly` scope.
- **Gmail check is manual** ("Check Gmail now"), at most 25 matching emails per check.
- **Email matching is by company name or sender domain:** mail from a recruiter's personal address isn't found.
- **One API process:** agent runs and live events live in memory; several instances would need a task queue and shared pub/sub.
- **No password reset, email verification or "log out everywhere"** yet.
- **Text PDFs only** (no OCR); free-tier Groq can be busy for all models.

## Possible next steps

- Scheduled Gmail checks per user, or Gmail push notifications.
- Password reset, email verification and "log out everywhere".
- An official job API (for example Adzuna) behind `load_job_from_url()`.

Full technical details (architecture, API, database, agents, tests): [docs/project-overview.html](docs/project-overview.html).

## License

[MIT](LICENSE)
