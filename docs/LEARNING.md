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

**Run:**
```bash
python -m scripts.check_db
python -m scripts.cli resume ~/resume.pdf
python -m scripts.cli job --file sample_jd.txt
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

**Run:** `python -m scripts.cli match <job_id>`. You should see a score with its formula, matched skills marked `[exact]` or `[semantic]` with quotes from your resume, the missing skills, and 3 tips.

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
python -m scripts.agent start <job_id>    # watch the steps; press q at the approval prompt
python -m scripts.agent resume <thread_id>  # NEW process: state loaded from MongoDB; press a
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
3. *Why is "ready" the first status and never "submitted"?* The app is designed never to apply automatically. The human always takes the final step.

---

## Phase 7: Polish

- `README.md`: features, architecture diagrams (Mermaid), design decisions, how to run.
- `.github/workflows/ci.yml`:
  - backend: pytest against a MongoDB service container, with no API key, because tests use fakes;
  - frontend: typecheck and build.
- `.gitignore`: `.env`, `models/`, `__pycache__`, `node_modules`, `*.pdf` (your resume never gets committed).
- `docs/DEMO_SCRIPT.md`: a 2–3 minute video plan.

**Interview questions:**
1. *How does your CI test AI code without an API key?* Every agent accepts injected models and embedders. CI uses fakes, so it is free, deterministic, and can't leak a key.
2. *What would you change for production?*
   - auth and multi-user profiles (right now it's one profile, `_id: "me"`);
   - a task queue (for example Celery or Arq) instead of an in-process thread pool;
   - Redis pub/sub for SSE across several server instances;
   - Atlas with a restricted IP list;
   - rate limiting.
3. *Biggest lesson?* LLMs are great at language and unreliable at facts and rules. Let them write, but let code decide what is true, what is allowed, and what the score is.
