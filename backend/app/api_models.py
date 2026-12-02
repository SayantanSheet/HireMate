"""Pydantic models for every API input and output (the frontend's types mirror these)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.schemas import Job, MatchResult, Profile

AppStatus = Literal["ready", "applied", "interview", "rejected", "offer"]
APP_STATUSES: tuple[str, ...] = ("ready", "applied", "interview", "rejected", "offer")


class ProfileOut(Profile):
    id: str
    updated_at: Optional[datetime] = None


class JobIn(BaseModel):
    text: Optional[str] = Field(default=None, max_length=30_000)
    url: Optional[str] = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def exactly_one(self):
        if bool((self.text or "").strip()) == bool((self.url or "").strip()):
            raise ValueError("Send either 'text' or 'url' (exactly one).")
        return self


class JobOut(Job):
    id: str
    created_at: datetime
    match: Optional[MatchResult] = None
    match_score: Optional[int] = None


class RunStarted(BaseModel):
    thread_id: str


class ReviewOut(BaseModel):
    approved: bool
    problems: list[str] = []
    version: int = 0


class RunState(BaseModel):
    thread_id: str
    job_id: Optional[str] = None
    status: Literal["running", "waiting_for_human", "done", "error", "unknown"]
    waiting_for_human: bool
    match: Optional[MatchResult] = None
    cover_letter: Optional[str] = None
    letter_version: int = 0
    review: Optional[ReviewOut] = None
    rewrite_count: int = 0
    feedback_left: int = 0
    application_id: Optional[str] = None
    error: Optional[str] = None
    events: list[dict] = []


class DecisionIn(BaseModel):
    action: Literal["approve", "edit", "feedback"]
    text: Optional[str] = Field(default=None, max_length=10_000)


class ApplicationOut(BaseModel):
    id: str
    thread_id: Optional[str] = None
    job_id: str
    title: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None
    score: Optional[int] = None
    cover_letter: str
    edited_by_human: bool = False
    status: AppStatus
    created_at: datetime
    updated_at: datetime


class StatusPatch(BaseModel):
    status: AppStatus


class Stats(BaseModel):
    has_profile: bool
    profile_name: Optional[str] = None
    skills_count: int = 0
    jobs_count: int = 0
    applications_by_status: dict[str, int]
    average_match_score: Optional[float] = None


# ---------------- Gmail suggestions (Phase D) ----------------

class SuggestionEmail(BaseModel):
    """Only these email fields are ever stored or shown (no body)."""
    date: datetime
    sender_address: str
    sender_domain: str
    subject: str
    snippet: str


class SuggestionOut(BaseModel):
    id: str
    application_id: str
    company: Optional[str] = None
    title: Optional[str] = None
    from_status: AppStatus
    to_status: AppStatus
    category: Literal["interview", "assessment", "rejection", "offer"]
    confidence: float
    evidence: str
    suspicious: bool = False
    email: SuggestionEmail
    state: Literal["pending", "accepted", "dismissed"]
    created_at: datetime


class SuggestionCount(BaseModel):
    pending: int


class CheckReportOut(BaseModel):
    searched: int
    new: int
    suggestions: int
    no_match: int
    not_suggested: int
    failed: int
    tracked_applications: int
