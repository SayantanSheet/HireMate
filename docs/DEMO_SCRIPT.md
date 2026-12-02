# Demo video script (max 3 minutes)

**Before recording:**
- Use a **demo resume** (a made-up person) and a **demo Gmail account**, not your real ones, because the video will be public.
- Start everything: `uvicorn app.main:app --port 8000` (backend connected to your MongoDB Atlas cluster) and `npm run dev`. Open `http://localhost:3000`.
- Prepare one email in the demo Gmail inbox from a company you will track, e.g. subject "Interview invitation - Junior AI Engineer". Gmail must already be configured (see [GMAIL_SETUP.md](GMAIL_SETUP.md)).
- Browser zoom about 110%. Close other tabs.

| Time | Screen | What to say |
|---|---|---|
| 0:00–0:15 | /signup: create an account, land on the dashboard | "This is HireMate, a multi-agent assistant that prepares honest job applications. Every user has their own account and sees only their own data. It never applies for me and never sends an email; I stay in control." |
| 0:15–0:30 | /resume: upload PDF | "A parser agent turns my resume into a structured profile, then code deletes anything the model returned that isn't in the PDF. Prompt is advice, code is the lock." |
| 0:30–0:55 | /jobs: paste a JD, open it | "The job is analysed and matched with RAG: exact matches first, then local embeddings plus an LLM check, where the quoted evidence must really be in my resume. The score is computed in Python; here's the formula." Point at the evidence quotes and the missing skills. |
| 0:55–1:30 | Generate cover letter, live timeline | "A supervisor coordinates a writer and a reviewer, streamed live over Server-Sent Events. If the reviewer catches a claim that isn't in my resume, the writer rewrites, at most twice." |
| 1:30–1:55 | Approval panel: send feedback, then approve | "The graph is paused with LangGraph's interrupt and checkpointed in MongoDB, so it survives a restart. I can approve, edit, or send feedback to the writer." |
| 1:55–2:10 | /applications: drag the card to Applied | "Approved letters land in my tracker. I apply myself, then move the card." |
| 2:10–2:45 | /settings: Gmail connected → /suggestions: Check Gmail now → **Accept** | "Gmail is connected read-only. Check Gmail now finds the interview email, an Email Classifier suggests Applied → Interview with a quote as evidence, and nothing changes until I click Accept." Show the card moving to Interview. |
| 2:45–3:00 | Terminal running `pytest` | "156 tests with fake models, fake Gmail and no API calls, running in GitHub Actions. Tech: FastAPI, LangGraph, Groq with model fallback, fastembed, MongoDB Atlas, Next.js and TypeScript." |
