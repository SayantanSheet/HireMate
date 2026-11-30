# Demo video script (2–3 minutes)

**Before recording:**
- Use a **demo resume** (a made-up person), not your real one, because the video will be public.
- Have one job already added so the score shows. Start everything: Docker MongoDB, `uvicorn app.main:app --port 8000` and `npm run dev`.
- Browser zoom about 110%. Close other tabs.

| Time | Screen | What to say |
|---|---|---|
| 0:00–0:15 | Dashboard | "This is HireMate, a multi-agent assistant that prepares honest job applications. It never applies for me; it prepares the material, and I stay in control." |
| 0:15–0:35 | /resume: upload PDF | "I upload my resume. A parser agent extracts a structured profile, and then code deletes anything the model returned that isn't actually in the PDF. Prompt is advice, code is the lock." |
| 0:35–1:00 | /jobs: paste a JD, open it | "I paste a job description. It's analysed and matched with RAG: exact matches first, then local embeddings plus an LLM check, where the quoted evidence must really be in my resume. The score is computed in Python, and here's the formula." Point at the evidence quotes and the missing skills. |
| 1:00–1:45 | Generate cover letter, then the live timeline | "A supervisor coordinates a writer and a reviewer. Watch the live timeline over Server-Sent Events. The reviewer caught a claim that isn't in my resume, so the writer rewrites. Code limits this to two rewrites." |
| 1:45–2:15 | Approval panel: send feedback, then approve | "The graph is paused with LangGraph's interrupt. I can approve, edit, or send feedback; feedback goes back to the writer. The state is checkpointed in MongoDB, so I could restart the server and continue." (Optional: restart the backend and refresh the page to show the timeline still there.) |
| 2:15–2:40 | /applications: drag a card to Applied | "Approved letters land in my tracker. I apply myself, then move the card. The dashboard counts come from MongoDB aggregation." |
| 2:40–3:00 | README diagram or terminal running `pytest` | "Everything is tested with fake models: 62 tests, no API calls, running in GitHub Actions. Tech: FastAPI, LangGraph, Groq with model fallback, fastembed, MongoDB, Next.js and TypeScript." |

**Screenshots for the README** are in `docs/screenshots/` (`<page>-<desktop|phone>-<light|dark>.png`), taken with the fictional demo candidate.
