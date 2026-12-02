"""HireMate API (FastAPI).

Run:  uvicorn app.main:app --reload --port 8000      then open http://localhost:8000/docs

Rules kept here:
  - API key and MONGODB_URI stay in the backend (.env); nothing secret goes to the browser.
  - CORS allows only the Next.js frontend origin(s), with cookies (credentials).
  - Every data endpoint needs a logged-in user (cookie session, see app/auth.py).
  - CSRF: the session cookie is SameSite=Lax, and every state-changing request must carry the
    custom header X-HireMate-CSRF (a custom header forces a CORS preflight, which other
    websites cannot pass).
  - MongoDB connects once at startup (lifespan) and closes at shutdown.
  - The app NEVER submits an application; it only prepares material.
"""
from __future__ import annotations

import asyncio
import os
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app import auth, db, email_suggestions, gmail_oauth
from app.agents import email_classifier, job_analyzer, matcher, resume_parser
from app.api_models import (
    ApplicationOut, CheckReportOut, DecisionIn, JobIn, JobOut, ProfileOut, RunStarted, RunState, Stats, StatusPatch,
    SuggestionCount, SuggestionOut,
)
from app.config import AuthSettings, ConfigError, GmailSettings, get_auth_settings, get_gmail_settings
from app.llm import AllModelsFailed
from app.logging_setup import get_logger
from app.run_hub import RunHub
from app.runner import AgentRunner
from app.gmail_reader import GmailAccessExpired, HttpGmailReader
from app.repository import StaleSuggestion, UserData, delete_user
from app.schemas import Profile

log = get_logger(__name__)


# ---------- services: real by default, fakes in tests ----------

def _persist_event(thread_id: str, event: dict, status: str | None) -> None:
    from datetime import datetime, timezone

    from app.sync_store import sync_db
    update: dict[str, Any] = {"$push": {"events": event}, "$set": {"updated_at": datetime.now(timezone.utc)}}
    if status:
        update["$set"]["status"] = status
    sync_db().runs.update_one({"_id": thread_id}, update)


def _real_runner() -> AgentRunner:
    from app.wiring import real_runner
    return real_runner()


@dataclass
class Services:
    parse_resume: Callable = resume_parser.parse_resume
    analyze_job: Callable = job_analyzer.analyze_job
    load_job_from_url: Callable = job_analyzer.load_job_from_url
    match: Callable = matcher.match_profile_to_job
    runner_factory: Callable[[], AgentRunner] = _real_runner
    persist_event: Callable = _persist_event
    google_client_factory: Callable[[GmailSettings], Any] = gmail_oauth.GoogleOAuthClient
    gmail_reader_factory: Callable[[GmailSettings, str], Any] = HttpGmailReader   # (settings, refresh token)
    classify_email: Callable = email_classifier.classify_email
    _runner: AgentRunner | None = field(default=None, repr=False)

    @property
    def runner(self) -> AgentRunner:
        if self._runner is None:
            self._runner = self.runner_factory()
        return self._runner


FROM_ENV: Any = object()   # create_app(gmail_settings=FROM_ENV): read backend/.env at startup
CSRF_HEADER = "X-HireMate-CSRF"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def create_app(services: Services | None = None, mongo_uri: str | None = None, db_name: str | None = None,
               auth_settings: AuthSettings | None = None,
               gmail_settings: GmailSettings | None = FROM_ENV) -> FastAPI:
    services = services or Services()
    hub = RunHub(persist=lambda t, e, s: services.persist_event(t, e, s))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.auth_settings is None:
            app.state.auth_settings = get_auth_settings()   # fail at startup if JWT_SECRET is missing
        if app.state.gmail_settings is FROM_ENV:
            app.state.gmail_settings = get_gmail_settings()  # None = Gmail feature off
        gs = app.state.gmail_settings
        app.state.google_client = services.google_client_factory(gs) if gs is not None else None
        await db.connect(mongo_uri, db_name)   # raises DatabaseUnavailable with a clear message
        try:
            await db.ensure_indexes()
            yield
        finally:   # always disconnect, even if startup or a request handler blew up
            hub.shutdown()
            await db.close()

    app = FastAPI(title="HireMate API", version="1.0", lifespan=lifespan)
    app.state.hub, app.state.services, app.state.auth_settings = hub, services, auth_settings
    app.state.gmail_settings, app.state.google_client = gmail_settings, None

    app.add_middleware(CsrfHeaderMiddleware)
    # added last = runs first, so preflight (OPTIONS) and CORS headers are handled before the CSRF check
    origins = os.getenv("FRONTEND_ORIGINS", "").strip() or "http://localhost:3000,http://127.0.0.1:3000"
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in origins.split(",") if o.strip()],
                       allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", CSRF_HEADER])

    # ---------- friendly errors (no stack traces, no secrets) ----------
    def _err(status: int):
        async def handler(_: Request, exc: Exception):
            return JSONResponse(status_code=status, content={"detail": str(exc)})
        return handler

    app.add_exception_handler(resume_parser.ResumeError, _err(400))
    app.add_exception_handler(job_analyzer.JobSourceError, _err(400))
    app.add_exception_handler(AllModelsFailed, _err(503))
    app.add_exception_handler(db.DatabaseUnavailable, _err(503))
    app.add_exception_handler(ConfigError, _err(500))

    # ---------- health ----------
    @app.get("/api/health")
    async def health() -> dict:
        await db.get_db().command("ping")
        return {"ok": True}

    # every route on `protected` requires a logged-in user
    protected = APIRouter(dependencies=[Depends(auth.current_user)])

    # ---------- resume ----------
    @protected.post("/api/resume", response_model=ProfileOut)
    async def upload_resume(file: UploadFile = File(...), repo: UserData = Depends(auth.user_data)):
        data = await file.read(resume_parser.MAX_PDF_BYTES + 1)
        text = resume_parser.read_pdf_bytes(data)
        profile = await asyncio.to_thread(services.parse_resume, text)
        await repo.save_profile(profile, resume_text=text)
        return await repo.get_profile()

    @protected.get("/api/resume", response_model=ProfileOut)
    async def get_resume(repo: UserData = Depends(auth.user_data)):
        profile = await repo.get_profile()
        if not profile:
            raise HTTPException(404, "No resume uploaded yet.")
        return profile

    @protected.put("/api/resume", response_model=ProfileOut)
    async def edit_resume(profile: Profile, repo: UserData = Depends(auth.user_data)):
        """You can correct the parsed profile by hand (you are the source of truth)."""
        if not await repo.get_profile():
            raise HTTPException(404, "Upload a resume first.")
        await repo.save_profile(profile)
        return await repo.get_profile()

    # ---------- jobs ----------
    @protected.post("/api/jobs", response_model=JobOut, status_code=201)
    async def add_job(body: JobIn, repo: UserData = Depends(auth.user_data)):
        if body.url:
            text, sources = await asyncio.to_thread(services.load_job_from_url, body.url)
            job = await asyncio.to_thread(services.analyze_job, text, None, body.url, sources)
        else:
            text = body.text or ""
            job = await asyncio.to_thread(services.analyze_job, text)
        job_id = await repo.save_job(job, text)
        profile = await repo.get_profile(with_text=True)
        if profile:  # match right away so the list can show a score badge
            try:
                saved = await repo.get_job(job_id)
                result = await asyncio.to_thread(services.match, profile, saved)
                await repo.save_match(job_id, result)
            except AllModelsFailed as e:
                log.warning("Matching skipped: %s", e)
        return await repo.get_job(job_id)

    @protected.get("/api/jobs", response_model=list[JobOut])
    async def list_jobs(repo: UserData = Depends(auth.user_data)):
        return await repo.list_jobs()

    @protected.get("/api/jobs/{job_id}", response_model=JobOut)
    async def get_job(job_id: str, repo: UserData = Depends(auth.user_data)):
        job = await repo.get_job(job_id)
        if not job:
            raise HTTPException(404, "Job not found.")
        return job

    @protected.post("/api/jobs/{job_id}/match", response_model=JobOut)
    async def rematch(job_id: str, repo: UserData = Depends(auth.user_data)):
        job = await repo.get_job(job_id)
        profile = await repo.get_profile(with_text=True)
        if not job or not profile:
            raise HTTPException(404, "Need a saved resume and job.")
        result = await asyncio.to_thread(services.match, profile, job)
        await repo.save_match(job_id, result)
        return await repo.get_job(job_id)

    # ---------- agent runs ----------
    @protected.post("/api/jobs/{job_id}/run", response_model=RunStarted, status_code=202)
    async def start_run(job_id: str, repo: UserData = Depends(auth.user_data)):
        job = await repo.get_job(job_id)
        profile = await repo.get_profile(with_text=True)
        if not job:
            raise HTTPException(404, "Job not found.")
        if not profile:
            raise HTTPException(400, "Upload your resume first.")
        thread_id = str(uuid.uuid4())
        await repo.create_run(thread_id, job_id)
        runner = services.runner
        hub.launch(thread_id, lambda: runner.start(thread_id, job_id, profile, job))
        return {"thread_id": thread_id}

    async def owned_run(thread_id: str, repo: UserData = Depends(auth.user_data)) -> dict:
        """Runs before any run endpoint (also before an SSE stream starts): the thread must be
        one of YOUR runs. Someone else's run gets the same 404 as a run that doesn't exist."""
        run = await repo.get_run(thread_id)
        if not run:
            raise HTTPException(404, "Run not found.")
        return run

    async def _state(run: dict) -> dict:
        thread_id = run["_id"]
        st = await asyncio.to_thread(services.runner.status, thread_id)
        ch = hub.channel(thread_id)
        events = ch.events if ch else run.get("events", [])
        last_error = next((e.get("message") for e in reversed(events) if e.get("type") == "error"), None)
        if hub.is_running(thread_id):
            status = "running"
        elif st["waiting_for_human"]:
            status = "waiting_for_human"
        elif st["finished"] and st["application_id"]:
            status = "done"
        elif st["finished"]:
            # the graph reached END without saving (e.g. the step limit hit before any letter
            # existed). Report it instead of leaving the page on "working..." forever.
            status = "error"
            last_error = last_error or ("This run stopped before a cover letter was saved. "
                                        "Start a new run from the job page.")
        elif last_error or run.get("status") == "error":
            status = "error"
        else:
            status = "unknown"
        return {**st, "job_id": st.get("job_id") or run.get("job_id"), "status": status,
                "error": last_error if status == "error" else None,
                "events": [{k: v for k, v in e.items() if k in ("type", "node", "summary", "message", "at")}
                           for e in events]}

    @protected.get("/api/runs/{thread_id}", response_model=RunState)
    async def run_state(run: dict = Depends(owned_run)):
        return await _state(run)

    @protected.get("/api/runs/{thread_id}/stream", response_class=EventSourceResponse)
    async def run_stream(request: Request, run: dict = Depends(owned_run)) -> AsyncIterator[ServerSentEvent]:
        """Server-Sent Events: one event per agent step, live.

        All events use the default "message" type (the kind is in data.type), because a
        custom SSE event named "error" would clash with EventSource's own onerror."""
        ch = hub.channel(run["_id"])
        if ch is None:  # e.g. after a server restart: replay the saved timeline once
            state = await _state(run)
            for e in state["events"]:
                yield ServerSentEvent(data=e)
            yield ServerSentEvent(data={"type": "state", "status": state["status"]})
            yield ServerSentEvent(data={"type": "end"})
            return
        i = 0
        while True:
            events = ch.events[i:]
            for e in events:
                yield ServerSentEvent(data=_light(e))
            i += len(events)
            if not ch.running and i >= len(ch.events):
                break
            if await request.is_disconnected():
                break
            await asyncio.sleep(0.25)
        yield ServerSentEvent(data={"type": "end"})

    @protected.post("/api/runs/{thread_id}/decision", response_model=RunStarted, status_code=202)
    async def decision(body: DecisionIn, run: dict = Depends(owned_run)):
        thread_id = run["_id"]
        st = await asyncio.to_thread(services.runner.status, thread_id)
        if not st["waiting_for_human"] or hub.is_running(thread_id):
            raise HTTPException(409, "This run is not waiting for your decision.")
        if body.action in ("edit", "feedback") and not (body.text or "").strip():
            raise HTTPException(422, f"'{body.action}' needs text.")
        if body.action == "feedback" and st["feedback_left"] <= 0:
            raise HTTPException(422, "No feedback rounds left. Approve or edit the letter.")
        runner = services.runner
        hub.launch(thread_id, lambda: runner.resume(thread_id, body.model_dump()))
        return {"thread_id": thread_id}

    @protected.post("/api/runs/{thread_id}/retry", response_model=RunStarted, status_code=202)
    async def retry(run: dict = Depends(owned_run)):
        thread_id = run["_id"]
        state = await _state(run)
        if state["status"] not in ("error", "unknown"):
            raise HTTPException(409, "Only a failed run can be retried.")
        if state["finished"]:
            raise HTTPException(409, "This run has already ended. Start a new run from the job page.")
        runner = services.runner
        hub.launch(thread_id, lambda: runner.retry(thread_id))
        return {"thread_id": thread_id}

    # ---------- applications (tracker) ----------
    @protected.get("/api/applications", response_model=list[ApplicationOut])
    async def list_applications(repo: UserData = Depends(auth.user_data)):
        return await repo.list_applications()

    @protected.patch("/api/applications/{app_id}", response_model=ApplicationOut)
    async def patch_application(app_id: str, body: StatusPatch, repo: UserData = Depends(auth.user_data)):
        doc = await repo.update_application_status(app_id, body.status)
        if not doc:
            raise HTTPException(404, "Application not found.")
        return doc

    @protected.get("/api/stats", response_model=Stats)
    async def stats(repo: UserData = Depends(auth.user_data)):
        return await repo.stats()

    # ---------- Gmail suggestions (human-in-the-loop) ----------
    checking: set[str] = set()   # users with a Gmail check in progress (one at a time each)

    @protected.post("/api/gmail/check", response_model=CheckReportOut)
    async def check_gmail(repo: UserData = Depends(auth.user_data)):
        """Manual "Check Gmail now". Only CREATES suggestions; never changes an application."""
        settings = app.state.gmail_settings
        if settings is None:
            raise HTTPException(503, "Gmail is not set up on this server. See docs/GMAIL_SETUP.md.")
        conn = await repo.get_gmail_connection()
        if not conn:
            raise HTTPException(409, "Connect Gmail in Settings first.")
        try:
            refresh_token = gmail_oauth.TokenCipher(settings.token_key).decrypt(conn["refresh_token_enc"])
        except gmail_oauth.GmailTokenUnreadable as e:
            await repo.set_gmail_needs_reconnect(True)
            raise HTTPException(409, str(e)) from None
        key = str(repo.user_id)
        if key in checking:
            raise HTTPException(409, "A Gmail check is already running. Wait a moment.")
        checking.add(key)
        try:
            reader = services.gmail_reader_factory(settings, refresh_token)
            report = await email_suggestions.check_gmail(repo, reader, services.classify_email)
        except GmailAccessExpired:
            await repo.set_gmail_needs_reconnect(True)
            raise HTTPException(409, "Gmail access has expired (in Google's Testing mode it lasts 7 days). "
                                     "Reconnect Gmail in Settings.") from None
        except gmail_oauth.GoogleOAuthError as e:
            raise HTTPException(502, str(e)) from None
        finally:
            checking.discard(key)
        if conn.get("needs_reconnect"):
            await repo.set_gmail_needs_reconnect(False)
        return email_suggestions.report_dict(report)

    @protected.get("/api/suggestions", response_model=list[SuggestionOut])
    async def list_suggestions(repo: UserData = Depends(auth.user_data)):
        return await repo.list_suggestions("pending")

    @protected.get("/api/suggestions/count", response_model=SuggestionCount)
    async def count_suggestions(repo: UserData = Depends(auth.user_data)):
        return {"pending": await repo.count_pending_suggestions()}

    @protected.post("/api/suggestions/{suggestion_id}/accept", response_model=ApplicationOut)
    async def accept_suggestion(suggestion_id: str, repo: UserData = Depends(auth.user_data)):
        """YOU accept: only now does the application's status change (history source: "gmail")."""
        try:
            doc = await repo.accept_suggestion(suggestion_id, learn_domain=email_suggestions.domain_to_learn)
        except StaleSuggestion as e:
            raise HTTPException(409, str(e)) from None
        if not doc:
            raise HTTPException(404, "Suggestion not found.")
        return doc

    @protected.post("/api/suggestions/{suggestion_id}/dismiss", status_code=204)
    async def dismiss_suggestion(suggestion_id: str, repo: UserData = Depends(auth.user_data)):
        if not await repo.dismiss_suggestion(suggestion_id):
            raise HTTPException(404, "Suggestion not found.")
        return None

    # ---------- account ----------
    @protected.delete("/api/account", status_code=204)
    async def delete_account(body: auth.PasswordConfirm, request: Request, response: Response,
                             user: dict = Depends(auth.current_user),
                             repo: UserData = Depends(auth.user_data)):
        """Delete my account and ALL my data. Needs the password again (a stolen open
        session alone can't wipe an account). Data goes first, the user document last,
        so a failure half-way can simply be retried."""
        if not await auth.verify_password_async(user["password_hash"], body.password):
            raise HTTPException(403, "Wrong password.")
        if any(hub.is_running(t) for t in await repo.run_ids()):
            raise HTTPException(409, "An agent run is still working. Wait for it to finish, then try again.")
        await gmail_oauth.revoke_and_forget(request, repo)   # give Gmail access back to Google too
        await repo.delete_all()
        await delete_user(user)
        auth.clear_session_cookie(response, app.state.auth_settings)
        log.info("Account deleted")
        return None

    app.include_router(auth.router)
    app.include_router(gmail_oauth.router)   # its endpoints use auth.user_data / check the login themselves
    app.include_router(protected)
    return app


class CsrfHeaderMiddleware:
    """State-changing /api requests must send `X-HireMate-CSRF: 1`.

    A plain HTML form or <img> on another site cannot add custom headers, and a cross-site
    fetch() that adds one triggers a CORS preflight that only our frontend origin passes.
    Plain ASGI (not BaseHTTPMiddleware) so it never buffers or disturbs SSE streams."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope["type"] == "http" and scope["method"] in UNSAFE_METHODS
                and scope["path"].startswith("/api/")):
            headers = dict(scope.get("headers") or [])
            if headers.get(CSRF_HEADER.lower().encode()) != b"1":
                response = JSONResponse(status_code=403, content={"detail": "Missing CSRF header."})
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _light(e: dict) -> dict:
    """SSE payload: drop the big match object; the page fetches full state when needed."""
    return {k: v for k, v in e.items() if k != "match"}


app = create_app()  # uvicorn app.main:app  (nothing connects until startup)
