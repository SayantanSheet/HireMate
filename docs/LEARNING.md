# HireMate: phase-by-phase learning notes

For each phase: what we built and why, how to run it, what you should see, and 3 interview questions.
Read it alongside the code; every file has comments explaining the "why".

---

## Phase 1: Backend core

**What and why.** This is the base every agent stands on:
- **Settings** (`app/config.py`) are read from `.env`, so no secret ever sits in the code.
- **A model factory with fallback** (`app/llm.py`): Groq's free tier often answers 429 (too many requests) or 503 (overloaded), so we try the next model automatically.
- **Pydantic schemas** (`app/schemas.py`) are the shape the LLM must return, the shape of the MongoDB documents, and later the API responses.
- **Two agents:**
  - The Resume Parser turns a PDF into a Profile.
  - The Job Analyzer turns text or a URL into a Job.

  Both use `with_structured_output`.
- **The first code lock:** `ground_profile()` deletes any skill, company or link the model returned that isn't in the PDF text, and any achievement with a number that isn't there.
- **MongoDB access:** `app/db.py` holds the connection; the official async PyMongo client connects once and pings. `app/repository.py` holds all reads and writes.
- **Database = MongoDB Atlas only.** Put your cluster's connection string in `backend/.env`, for example `MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>.mongodb.net/hiremate`. The config refuses a local MongoDB on purpose.

**Run:**
```bash
python -m scripts.check_db
python -m scripts.cli --email you@example.com resume ~/resume.pdf   # --email since Phase B
python -m scripts.cli --email you@example.com job --file sample_jd.txt
pytest -p no:anyio
```
You should see:
- `check_db`: `Connected to MongoDB ..., indexes ready.`
- `cli resume`: `Saved profile for: <name>` plus counts. The log says `removed N ungrounded items`; that is the code lock at work.

**Interview questions:**
1. *Why enforce "don't invent" in code if the prompt already says it?* An LLM is probabilistic and can't guarantee it follows instructions; a code check always runs. So after the model answers, every skill, company and number is compared with the source text and anything missing is deleted.
2. *How do you handle rate limits on a free LLM tier?* A fallback chain across models with `max_retries=0`, so it switches fast. It only falls back on errors another model can fix (429, 5xx, network, malformed output). It fails fast on a bad key, and if all models fail it shows one friendly message.
3. *How do you test LLM code without calling the API?* Dependency injection: agents take a `models` parameter, and the tests pass a fake that returns fixed objects. Tests are free, fast and repeatable, and can simulate hallucinations and 429s.

---

## Phase 2: Matcher (RAG + Python score)

**What and why.** For each skill the job asks for, we look for **evidence** in the resume:
1. **Exact:** the skill word is in the resume (a whole-word regex, so "Go" doesn't match "Google"). No AI is needed.
2. **Semantic:** the resume is split into 40-word chunks with 10-word overlap, so a sentence cut at a chunk border still appears whole in the next chunk. We embed the chunks locally with fastembed `bge-small` and rank them by cosine similarity. If the best chunk is close (≥ 0.62), the LLM checks whether it really shows the skill and must quote it. **Code lock:** the quote must exist in the retrieved chunks.
3. **Otherwise:** the skill is missing.

The **score is computed in Python** (required = weight 2, nice-to-have = weight 1), and the formula is shown to the user. Tips come from the LLM, but a code lock removes any tip that tells you to *claim* a missing skill. In testing the model suggested writing "Proficient with PostgreSQL" even though PostgreSQL isn't in the resume, and the lock caught it. The result is saved in the job document (`jobs.match`).

**Run:** `python -m scripts.cli --email you@example.com match <job_id>`. You should see a score with its formula, matched skills marked `[exact]` or `[semantic]` with quotes from your resume, the missing skills, and 3 tips.

**Interview questions:**
1. *Why not let the LLM give the score?* An LLM's number isn't reproducible or explainable. A formula over verified matches gives the same score every time, can be shown to the user, and can't be talked up.
2. *Why chunk with overlap?* Without overlap, a sentence that crosses a chunk border is split, and neither half embeds well. Overlap keeps every sentence whole in at least one chunk.
3. *How do you stop RAG answers from inventing evidence?* Retrieval limits what the model sees, and then code checks that the quoted evidence is really a substring of the retrieved chunks. If it isn't, the skill counts as missing.

---

## Phase 3: The full agent graph

**What and why.** A LangGraph `StateGraph` using the supervisor pattern:
- **Worker nodes:** Matcher, Writer, Reviewer, Human, Tracker. Each reports back to the Supervisor.
- **Supervisor:** code computes `allowed_steps(state)`, and the LLM only picks when there is a real choice ("rewrite again or show the human now?"). If the LLM proposes a forbidden step, code overrides it. The locks:
  - no letter without a match;
  - no human or finish without a reviewed letter;
  - at most 2 automatic rewrites;
  - at most 3 feedback rounds;
  - at most 40 steps (the longest legitimate run needs 31); at the limit the letter goes to the human, never a silent stop;
  - a refused human decision (empty edit, no feedback left) always returns to the human.
- **Reviewer:** two layers.
  - *Code checks:* numbers, links or emails not in the resume, and sentences that claim a missing skill (sentences about *learning* it are fine).
  - *LLM fact-check:* structured `{approved, problems}`.

  A letter is approved only if both layers pass.
- **Human:** `interrupt()` pauses the graph. `MongoDBSaver` stores every checkpoint, so the run survives a restart. `Command(resume={"action": ...})` continues it:
  - **approve:** the Tracker saves the application;
  - **edit:** your text becomes the final letter;
  - **feedback:** goes back to the Writer.
- **Tracker:** upserts by `thread_id`, so a repeated run never creates duplicates. The status starts as `ready`.

**Run:**
```bash
python -m scripts.agent --email you@example.com start <job_id> # watch the steps; press q at the approval prompt
python -m scripts.agent --email you@example.com resume <thread_id> # NEW process: state loaded from MongoDB; press a
```

**Interview questions:**
1. *How does human-in-the-loop work in LangGraph?* A node calls `interrupt(payload)`. The graph stops, and the checkpointer stores the state under a `thread_id`. Later, `graph.invoke(Command(resume=value), config)` re-runs that node, and `interrupt()` returns `value`. The code before `interrupt()` runs again, so it must have no side effects.
2. *Why put limits in the supervisor's code instead of its prompt?* A model can loop forever, skip the review, or "finish" early. `allowed_steps()` makes these states impossible whatever the model says, and it saves quota by not calling the LLM when only one step is possible.
3. *Why is the tracker an upsert?* After a crash or a retry, a node can run again from the last checkpoint. Keying on `thread_id` makes the write idempotent: one run gives one application.

---

## Phase 4: FastAPI + SSE

**What and why.**
- **Lifespan:** connects MongoDB once at startup and closes it at shutdown, with a clear error if it's unreachable.
- **Pydantic models** for every input and output; ObjectId becomes a string.
- **CORS** allows only the Next.js dev server.
- **Agent runs** execute in a thread pool (`RunHub`), because the MongoDB checkpointer is synchronous. Events are buffered in memory for live **SSE**, using FastAPI's built-in `EventSourceResponse` with automatic keep-alive pings, and saved in `runs.events`. After a restart, the stream replays the saved timeline.
- `POST /retry` continues a failed run from its last checkpoint.

Problems the real tests caught and fixed:
- A model returned an *empty* letter without raising an error, so the Writer now treats an empty answer like a failure and tries the next model.
- A custom SSE event named `error` would clash with `EventSource.onerror`, so every event uses the default type and carries its kind in `data.type`.

**Run:** `uvicorn app.main:app --reload --port 8000`, then open http://localhost:8000/docs.
```bash
curl localhost:8000/api/stats
curl -X POST localhost:8000/api/jobs/<id>/run          # -> {"thread_id": ...}
curl -N localhost:8000/api/runs/<thread_id>/stream     # live "data: {...}" lines
curl -X POST localhost:8000/api/runs/<thread_id>/decision -H 'Content-Type: application/json' -d '{"action":"approve"}'
```

**Interview questions:**
1. *SSE vs WebSockets?* SSE is one-way (server to browser) over plain HTTP. The browser's `EventSource` reconnects automatically, and it is enough for streaming progress. WebSockets are two-way and more complex; we don't need them, because decisions go through normal POSTs.
2. *How do you run blocking code in an async server?* `asyncio.to_thread` for short calls (LLM, embeddings) and a thread pool for long graph runs, so the event loop keeps serving other requests.
3. *How do you keep secrets out of the frontend?* The API key and DB URI exist only in `backend/.env`. The browser talks only to our API, and CORS is limited to our own origin. Errors return friendly messages, never stack traces or URIs.

---

## Phase 5: Next.js frontend

**What and why.**
- Pages built with the App Router:
  - `/`: dashboard;
  - `/resume`: upload and an editable profile;
  - `/jobs`: paste text or a URL, score badges;
  - `/jobs/[id]`: score, evidence, missing skills, tips;
  - `/runs/[thread]`: live timeline and letter editor;
  - `/applications`: the tracker board.
- **One types file** (`lib/types.ts`) mirrors the Pydantic models, and a typed API client (`lib/api.ts`) uses it. TypeScript runs in strict mode with `noUncheckedIndexedAccess`.
- Every page has loading, empty and error states.
- The run page opens an `EventSource`, resets its list on (re)connect because the server replays the timeline, and closes the stream on `end` to stop auto-reconnect.
- Editing the letter switches the button to "Save my edit & approve".

**Run:** `npm run dev`, then open http://localhost:3000. Before committing, run `npm run typecheck && npm run build`.

**Interview questions:**
1. *Why one shared types file?* It's a single source of truth for the API contract. If the backend changes a field, the compiler shows every place in the UI that needs updating.
2. *How does the live timeline handle reconnects?* The server replays all events from the start, the client clears its list in `onopen`, and the client closes the stream on the `end` event so `EventSource` doesn't reconnect forever.
3. *What's an optimistic update?* The tracker board moves the card immediately, then calls the API. If the API call fails, it restores the previous state and shows the error.

---

## Phase 6: Tracker + dashboard

**What and why.**
- **Applications board:** one column per status. You can drag and drop (HTML5) or use a dropdown. `PATCH` also pushes onto `status_history`, so you keep a timeline.
- **Dashboard:** its numbers come from **MongoDB aggregation pipelines**:
  - `$group` by status gives the applications per status;
  - `$match` plus `$avg` gives the average match score.

  The database does the counting, not Python loops.

**Interview questions:**
1. *Why aggregate in the database?* Less data travels over the network, the database's indexes help, and the logic stays in one place. Here `applications.status` is indexed.
2. *Which indexes did you add and why?*
   - `jobs.created_at`: for the newest-first list.
   - `applications.status`: for the board and the counts.
   - `applications.job_id`, `runs.job_id`: for lookups.
   - The checkpointer creates its own compound index on `thread_id`/`checkpoint_id`.

   *(Phase B replaced these with compound indexes that start with `user_id`; see below.)*
3. *Why is "ready" the first status and never "submitted"?* The app is designed never to apply automatically. The human always takes the final step.

---

## Phase 7: Polish

- `README.md`: features, architecture diagrams (Mermaid), design decisions, how to run.
- `.github/workflows/ci.yml`:
  - backend: pytest against a throwaway test database, with no API key, because tests use fakes;
  - frontend: typecheck and build.
- `.gitignore`: `.env`, `models/`, `__pycache__`, `node_modules`, `*.pdf` (your resume never gets committed).
- `docs/DEMO_SCRIPT.md`: a 2–3 minute video plan.

**Interview questions:**
1. *How does your CI test AI code without an API key?* Every agent accepts injected models and embedders. CI uses fakes, so it is free, deterministic, and can't leak a key.
2. *What would you change for production?*
   - ~~auth and multi-user profiles~~ (done in Phases A and B below);
   - a task queue (for example Celery or Arq) instead of an in-process thread pool;
   - Redis pub/sub for SSE across several server instances;
   - an Atlas IP access list limited to the server (Atlas is already the only database);
   - rate limiting on the whole API (login is already rate-limited, Phase A).
3. *Biggest lesson?* LLMs are great at language and unreliable at facts and rules. Let them write, but let code decide what is true, what is allowed, and what the score is.

---

# Part 2: Accounts, multiple users and Gmail suggestions

Rule for all of Part 2: **keep everything that worked working**. Every phase ended with all old
tests passing, plus new ones.

---

## Phase A: Accounts and login

**What and why.** The backend owns login; there is no third-party auth service.
- **Passwords:** hashed with **argon2id** (`argon2-cffi`), never stored, logged or returned. The rules are 8 to 128 characters; the upper limit stops someone making the server hash a megabyte of text. When the email is unknown, the code still checks the password against a dummy hash, so "no such user" takes as long as "wrong password" and timing doesn't reveal who has an account.
- **Session:** a signed **JWT** (HS256, `JWT_SECRET` from `.env`) in an `hm_session` cookie that is **httpOnly** (JavaScript can't read it), **SameSite=Lax**, and **Secure** when `APP_ENV=production`. It expires after 24 h. Nothing goes in localStorage.
- **Real logout:** every token carries `tv`, the user's `token_version`. `current_user` checks it against the database on every request. Logout increments it, so a copied cookie stops working too. A deleted user's token fails the same way.
- **Rate limit:** 5 failed logins per (email, IP) within 15 minutes gives a 429, even with the right password. Failures live in `login_failures`, a MongoDB collection with a TTL index (old rows delete themselves), so the limit is shared across processes.
- **CSRF:**
  - the cookie is SameSite=Lax;
  - CORS allows only the frontend origin, with credentials;
  - every POST/PUT/PATCH/DELETE must send `X-HireMate-CSRF: 1`, otherwise it gets a 403 from a small plain-ASGI middleware. A plain ASGI middleware (not `BaseHTTPMiddleware`) never buffers the SSE stream.
- **Frontend:**
  - `/login` and `/signup` pages;
  - `AuthProvider` asks the backend `/api/auth/me`;
  - `AppShell` is the gate: no user → `/login?next=…`, and `next` must be a local path, so it can't become an open redirect;
  - the sidebar has the user's email and "Log out";
  - `fetch` uses `credentials: "include"`, and `EventSource` uses `withCredentials: true`.

**Problems found and fixed.**
- `app = create_app()` runs when the module is imported, so reading `JWT_SECRET` there broke test imports and CI. Settings are now read in the lifespan (at startup).
- If you mix `localhost` and `127.0.0.1`, the browser treats them as different sites and the Lax cookie isn't sent. Use `localhost` everywhere.

**Run:** put `JWT_SECRET` in `backend/.env` (≥ 32 chars), start both servers, open `http://localhost:3000` → you're sent to `/login`.

**Interview questions:**
1. *Why an httpOnly cookie instead of localStorage?* Any script on the page can read localStorage, so one XSS bug would leak the token. httpOnly cookies are invisible to JavaScript. The cost is that browsers send cookies automatically, which is why CSRF needs its own defence.
2. *A JWT is stateless. How does your logout revoke it?* The token carries `token_version`, and every request compares it with the database. Logout increments the version, so all older tokens fail. That costs one indexed lookup per request.
3. *Why does a custom header stop CSRF?* An HTML form or an `<img>` tag on another site can't add custom headers. A cross-site `fetch` that adds one triggers a CORS preflight, which only our frontend origin passes.

---

## Phase B: Every user sees only their own data

**What and why.**
- `user_id` is on profiles, jobs, runs, applications (and later Gmail data). The fixed `_id: "me"` profile became one profile per user, with a unique index on `user_id`. That index is *partial*, so old ownerless documents can't clash with it.
- **Ownership lives in ONE place:** `UserData(user_id)` in `repository.py`. Every query goes through `_q()`, which adds `user_id`. Endpoints receive a `UserData` through `Depends(auth.user_data)` and have no other way to reach those collections, so no endpoint can forget the filter.
- **404, not 403**, for other users' items, so you can't probe which ids exist.
- **Runs:** an `owned_run` dependency checks the thread before stream, state, decision and retry. It has to be a dependency: `run_stream` is a generator, and an exception raised inside it would come *after* the 200 response had started.
- The graph's Tracker takes the application owner from the **server-side run record**, not from graph state.
- Dashboard aggregations start with `$match: {user_id}`. **Every index starts with `user_id`.**
- **Delete my account** (password required):
  - deletes the profile, jobs, runs, applications, Gmail data and the checkpoints of your threads (matched by thread id, because checkpoints have no `user_id`);
  - then deletes the user document **last**, so a half-finished delete can be retried;
  - is refused while one of your runs is still working.
- **Migration:** `scripts/migrate_to_multiuser.py` defaults to a dry run; `--apply` changes data. It is idempotent, never overwrites a profile, never touches owned data, and drops the obsolete single-field indexes.
- The CLI scripts take `--email`.

**Run:**
```bash
python -m scripts.migrate_to_multiuser --email you@example.com          # dry run
python -m scripts.migrate_to_multiuser --email you@example.com --apply
```

**Interview questions:**
1. *Why enforce ownership in the repository instead of each endpoint?* A check repeated in every endpoint fails as soon as someone adds an endpoint and forgets it. If endpoints can only get a pre-scoped `UserData`, the safe path is the only path, and there is one place to test.
2. *Why 404 instead of 403?* A 403 confirms the item exists. A 404 is the same answer as "doesn't exist", and the real owner loses nothing.
3. *Why do compound indexes start with `user_id`?* Every query filters by user first, often with a sort (`created_at`). `{user_id, created_at}` jumps straight to one user's documents, already in order.

---

## Phase C: Connect Gmail (read-only)

**What and why.** Connecting Gmail is **separate from login**, under **Settings**. It uses the Google OAuth 2.0 authorization-code flow with a backend callback. Setup guide: `docs/GMAIL_SETUP.md`.
- **`state`:** random, stored only as a hash, **single use**, valid for **10 minutes**, and **tied to the logged-in user**. It stops "login CSRF", where someone tricks you into connecting *their* mailbox. **PKCE** (S256) on top means a leaked `code` is useless without the verifier, which only the backend has.
- **Exactly one scope:** `gmail.readonly`. The callback checks the granted scopes, and anything else (more access, or you unticked the box) is revoked and refused.
- **Storage:** only the refresh token, **Fernet-encrypted** with `GMAIL_TOKEN_KEY`. Access tokens are never stored, and no token goes to the browser or the logs.
- **Disconnect:** revokes at Google, then *always* deletes the local copy, even if Google doesn't answer. Reconnect and account deletion revoke too.
- **Feature switch:** no Google settings → the feature is off and the rest of the app works. A half-finished setup fails loudly at startup, so a typo doesn't silently turn it off.

**Google's rules (checked December 2026):** `gmail.readonly` is a **restricted** scope. **Testing mode** allows up to 100 test users, and access **expires after 7 days**, so you then click Reconnect. A public launch needs app verification and a yearly third-party security assessment (CASA).

**Interview questions:**
1. *What does `state` protect against, and why tie it to the user?* Login CSRF: an attacker finishing *their* OAuth flow in *your* browser. A random, single-use state bound to your session means only the person who clicked Connect can finish it.
2. *Why PKCE on a confidential client that already has a secret?* Defence in depth. The code travels through the browser, redirects and logs, and without the verifier it can't be exchanged.
3. *Why encrypt the refresh token, with the key outside the database?* It is long-lived access to a mailbox. A leaked database or backup is useless without `GMAIL_TOKEN_KEY`, which lives only in the server's environment.

---

## Phase D: Gmail status suggestions (human-in-the-loop)

**What and why.** "Check Gmail now" (manual) **only creates suggestions**. An application changes only when you click **Accept**.
1. **One narrow Gmail search:** last 14 days, excluding sent mail, drafts and chats, matching only the companies of your Ready / Applied / Interview applications or their known sender domains. At most 25 messages. Company names are quoted and stripped of `" ( ) : [ ] { } \`, so a name can't inject Gmail search operators.
2. **Dedupe** by Gmail message id (`processed_emails`, unique per user).
3. **Code matches** each email to *your* applications, by company name as a whole word or by sender domain. Free-mail domains and job boards don't count. **No match → no AI call.**
4. **Email Classifier:** no tools, structured output (`category, application_id, confidence, evidence`). It sees only subject + snippet + the first 1500 characters, inside `<email>` tags, with a prompt that says the email is untrusted.
5. **`decide()` is the lock (pure code).** A suggestion exists only if:
   - category ≠ other and confidence ≥ 0.7;
   - the **evidence is an exact quote** (only whitespace may differ, minimum 8 characters);
   - the application is one **code matched** (so it is yours);
   - the move is **forward**, never out of Offer or Rejected.
6. **Store the minimum:** Gmail id, date, sender address and domain, subject, a 200-character snippet and the classification. Never the body.

**Accept and Dismiss.**
- **Accept:**
  - atomically flips the suggestion from pending to accepted, so a double click can't apply it twice;
  - updates the application **only if its status is still the one the suggestion was made for** (otherwise it rolls back and returns 409);
  - writes `status_history` with `source: "gmail"`;
  - remembers the sender domain, but only if it contains the company's name. An applicant-tracking system's shared mail domain would otherwise match every company.
- **Dismiss:** hides the suggestion forever.

**Read-only twice:** the token can only read, and `HttpGmailReader` talks to Gmail only through `_get` (HTTP GET). Emails that look like instructions to an AI get a ⚠ on their card. They still can't change anything without your click.

**Problems found and fixed.**
- When a test failed inside the app's lifespan, the code after `yield` never ran, so the MongoDB connection leaked into later tests (15 cascading errors). The lifespan now uses `try/finally`.
- Atlas connection hiccups can make DB tests *skip*; rerun before trusting the count.

**Interview questions:**
1. *How do you stop a prompt-injection email from changing data?* The model can't change data: it has no tools and returns a fixed shape. Code checks the quote, the matched application, the confidence and the direction, and the result is only a suggestion a human must accept. The prompt helps, but it isn't the boundary.
2. *Why match in code before calling the AI?* It's cheaper, unrelated mail never leaves your server, and the model can only choose among applications that code already tied to this email and that you own.
3. *How do you stop double processing and double accepting?* A unique per-user index on processed Gmail ids, and an atomic pending→accepted flip, plus an update conditioned on the expected current status.

---

## Phase E: Docs

- `README.md`: features, both diagrams (agents + Gmail suggestions), design decisions, `.env` table, migration, API, limitations.
- `docs/GMAIL_SETUP.md`: Google Cloud setup, step by step.
- `docs/project-overview.html`: accounts, ownership, Gmail sections, updated API, database, safety, testing, glossary.
- `backend/.env.example`: every variable, with no values.
