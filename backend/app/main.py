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

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app import auth, db, repository
from app.agents import job_analyzer, matcher, resume_parser
from app.api_models import (
    ApplicationOut, DecisionIn, JobIn, JobOut, ProfileOut, RunStarted, RunState, Stats, StatusPatch,
)
from app.config import AuthSettings, ConfigError, get_auth_settings
from app.llm import AllModelsFailed
from app.logging_setup import get_logger
from app.run_hub import RunHub
from app.runner import AgentRunner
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
    _runner: AgentRunner | None = field(default=None, repr=False)

    @property
    def runner(self) -> AgentRunner:
        if self._runner is None:
            self._runner = self.runner_factory()
        return self._runner


CSRF_HEADER = "X-HireMate-CSRF"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def create_app(services: Services | None = None, mongo_uri: str | None = None, db_name: str | None = None,
               auth_settings: AuthSettings | None = None) -> FastAPI:
    services = services or Services()
    hub = RunHub(persist=lambda t, e, s: services.persist_event(t, e, s))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.auth_settings is None:
            app.state.auth_settings = get_auth_settings()   # fail at startup if JWT_SECRET is missing
        await db.connect(mongo_uri, db_name)   # raises DatabaseUnavailable with a clear message
        await db.ensure_indexes()
        yield
        hub.shutdown()
        await db.close()

    app = FastAPI(title="HireMate API", version="1.0", lifespan=lifespan)
    app.state.hub, app.state.services, app.state.auth_settings = hub, services, auth_settings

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
    async def upload_resume(file: UploadFile = File(...)):
        data = await file.read(resume_parser.MAX_PDF_BYTES + 1)
        text = resume_parser.read_pdf_bytes(data)
        profile = await asyncio.to_thread(services.parse_resume, text)
        await repository.save_profile(profile, resume_text=text)
        return await repository.get_profile()

    @protected.get("/api/resume", response_model=ProfileOut)
    async def get_resume():
        profile = await repository.get_profile()
        if not profile:
            raise HTTPException(404, "No resume uploaded yet.")
        return profile

    @protected.put("/api/resume", response_model=ProfileOut)
    async def edit_resume(profile: Profile):
        """You can correct the parsed profile by hand (you are the source of truth)."""
        if not await repository.get_profile():
            raise HTTPException(404, "Upload a resume first.")
        await repository.save_profile(profile)
        return await repository.get_profile()

    # ---------- jobs ----------
    @protected.post("/api/jobs", response_model=JobOut, status_code=201)
    async def add_job(body: JobIn):
        if body.url:
            text, sources = await asyncio.to_thread(services.load_job_from_url, body.url)
            job = await asyncio.to_thread(services.analyze_job, text, None, body.url, sources)
        else:
            text = body.text or ""
            job = await asyncio.to_thread(services.analyze_job, text)
        job_id = await repository.save_job(job, text)
        profile = await repository.get_profile(with_text=True)
        if profile:  # match right away so the list can show a score badge
            try:
                saved = await repository.get_job(job_id)
                result = await asyncio.to_thread(services.match, profile, saved)
                await repository.save_match(job_id, result)
            except AllModelsFailed as e:
                log.warning("Matching skipped: %s", e)
        return await repository.get_job(job_id)

    @protected.get("/api/jobs", response_model=list[JobOut])
    async def list_jobs():
        return await repository.list_jobs()

    @protected.get("/api/jobs/{job_id}", response_model=JobOut)
    async def get_job(job_id: str):
        job = await repository.get_job(job_id)
        if not job:
            raise HTTPException(404, "Job not found.")
        return job

    @protected.post("/api/jobs/{job_id}/match", response_model=JobOut)
    async def rematch(job_id: str):
        job = await repository.get_job(job_id)
        profile = await repository.get_profile(with_text=True)
        if not job or not profile:
            raise HTTPException(404, "Need a saved resume and job.")
        result = await asyncio.to_thread(services.match, profile, job)
        await repository.save_match(job_id, result)
        return await repository.get_job(job_id)

    # ---------- agent runs ----------
    @protected.post("/api/jobs/{job_id}/run", response_model=RunStarted, status_code=202)
    async def start_run(job_id: str):
        job = await repository.get_job(job_id)
        profile = await repository.get_profile(with_text=True)
        if not job:
            raise HTTPException(404, "Job not found.")
        if not profile:
            raise HTTPException(400, "Upload your resume first.")
        thread_id = str(uuid.uuid4())
        await repository.create_run(thread_id, job_id)
        runner = services.runner
        hub.launch(thread_id, lambda: runner.start(thread_id, job_id, profile, job))
        return {"thread_id": thread_id}

    async def _state(thread_id: str) -> dict:
        run = await repository.get_run(thread_id)
        st = await asyncio.to_thread(services.runner.status, thread_id)
        if not run and not st["exists"]:
            raise HTTPException(404, "Run not found.")
        ch = hub.channel(thread_id)
        events = ch.events if ch else (run or {}).get("events", [])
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
        elif last_error or (run or {}).get("status") == "error":
            status = "error"
        else:
            status = "unknown"
        return {**st, "job_id": st.get("job_id") or (run or {}).get("job_id"), "status": status,
                "error": last_error if status == "error" else None,
                "events": [{k: v for k, v in e.items() if k in ("type", "node", "summary", "message", "at")}
                           for e in events]}

    @protected.get("/api/runs/{thread_id}", response_model=RunState)
    async def run_state(thread_id: str):
        return await _state(thread_id)

    @protected.get("/api/runs/{thread_id}/stream", response_class=EventSourceResponse)
    async def run_stream(thread_id: str, request: Request) -> AsyncIterator[ServerSentEvent]:
        """Server-Sent Events: one event per agent step, live.

        All events use the default "message" type (the kind is in data.type), because a
        custom SSE event named "error" would clash with EventSource's own onerror."""
        ch = hub.channel(thread_id)
        if ch is None:  # e.g. after a server restart: replay the saved timeline once
            state = await _state(thread_id)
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
    async def decision(thread_id: str, body: DecisionIn):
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
    async def retry(thread_id: str):
        state = await _state(thread_id)
        if state["status"] not in ("error", "unknown"):
            raise HTTPException(409, "Only a failed run can be retried.")
        if state["finished"]:
            raise HTTPException(409, "This run has already ended. Start a new run from the job page.")
        runner = services.runner
        hub.launch(thread_id, lambda: runner.retry(thread_id))
        return {"thread_id": thread_id}

    # ---------- applications (tracker) ----------
    @protected.get("/api/applications", response_model=list[ApplicationOut])
    async def list_applications():
        return await repository.list_applications()

    @protected.patch("/api/applications/{app_id}", response_model=ApplicationOut)
    async def patch_application(app_id: str, body: StatusPatch):
        doc = await repository.update_application_status(app_id, body.status)
        if not doc:
            raise HTTPException(404, "Application not found.")
        return doc

    @protected.get("/api/stats", response_model=Stats)
    async def stats():
        return await repository.stats()

    app.include_router(auth.router)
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
