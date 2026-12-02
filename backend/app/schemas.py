"""Pydantic models = the "shape" of our data.

The same classes are used for:
  1. with_structured_output(...)  -> the LLM must return this shape
  2. MongoDB documents             -> .model_dump()
  3. API responses (Phase 4)
Field descriptions are sent to the LLM, so they double as instructions.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class Experience(BaseModel):
    role: str = Field(description="Job title exactly as written in the resume")
    company: str = Field(description="Company name exactly as written")
    years: str | None = Field(
        default=None,
        description="Duration or date range as written, e.g. '2021-2023' or '1.5 years'. null if not written.",
    )
    achievements: list[str] = Field(
        default_factory=list, description="Bullet points as written; do not add numbers that are not there"
    )


class Education(BaseModel):
    degree: str = Field(description="Degree as written")
    institution: str = Field(description="School/university as written")
    year: str | None = Field(default=None, description="Year or range as written, null if missing")


class Project(BaseModel):
    name: str
    description: str = Field(default="", description="Short summary using only resume words")
    technologies: list[str] = Field(default_factory=list)
    link: str | None = Field(default=None, description="URL only if written in the resume")


class Profile(BaseModel):
    name: str | None = Field(default=None, description="Candidate's full name, null if missing")
    skills: list[str] = Field(default_factory=list, description="Skills explicitly listed or used in the resume")
    experience: list[Experience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)


class Job(BaseModel):
    title: str = Field(description="Job title")
    company: str | None = Field(default=None, description="Hiring company, null if not stated")
    location: str | None = Field(default=None, description="Location / remote, null if not stated")
    required_skills: list[str] = Field(default_factory=list, description="Must-have skills")
    nice_to_have_skills: list[str] = Field(default_factory=list, description="Optional / preferred skills")
    experience_needed: str | None = Field(default=None, description="e.g. '2+ years', null if not stated")
    # Filled by CODE, not by the LLM (the analyzer overwrites these):
    source_url: str | None = Field(default=None, description="Leave null")
    sources: list[str] = Field(default_factory=list, description="Leave empty")


# ---------------- Phase 2: match result ----------------

class SkillEvidence(BaseModel):
    skill: str
    evidence: str = Field(description="Exact text from the resume that proves the skill")
    how: str = Field(default="exact", description="'exact' (word found) or 'semantic' (verified by AI)")
    required: bool = True


class MatchResult(BaseModel):
    score: int = Field(ge=0, le=100, description="Computed in Python, never by the LLM")
    matched: list[SkillEvidence] = Field(default_factory=list)
    missing_required: list[str] = Field(default_factory=list)
    missing_nice: list[str] = Field(default_factory=list)
    tips: list[str] = Field(default_factory=list)
    formula: str = ""


# What the LLM is allowed to answer in the matcher (it does NOT give the score)
class SkillVerdict(BaseModel):
    skill: str
    supported: bool = Field(description="True only if the evidence clearly shows this skill")
    evidence: str = Field(default="", description="Copy the exact sentence from the given resume excerpts")


class MatchJudgement(BaseModel):
    verdicts: list[SkillVerdict] = Field(default_factory=list)
    tips: list[str] = Field(default_factory=list, description="Exactly 3 short, concrete tips")


# ---------------- Phase 3: graph decisions ----------------

class Review(BaseModel):
    approved: bool = Field(description="True only if every claim in the letter is supported by the profile")
    problems: list[str] = Field(default_factory=list, description="Each unsupported claim, quoted, with why")


class Route(BaseModel):
    next: str = Field(description="One of the allowed next steps")
    reason: str = Field(default="", description="One short sentence")


class Decision(BaseModel):
    """What the human sends when the graph is paused for approval."""
    action: str = Field(pattern="^(approve|edit|feedback)$")
    text: str | None = None


# ---------------- Gmail suggestions: email classifier output ----------------

class EmailClassification(BaseModel):
    """What the Email Classifier may say about ONE email. Code checks every field afterwards."""
    category: Literal["interview", "assessment", "rejection", "offer", "other"] = Field(
        description="interview = invited to / scheduling an interview; assessment = a test or take-home task; "
                    "rejection = they will not move forward; offer = a job offer; other = anything else "
                    "(newsletters, receipts, application confirmations, job alerts, unclear)")
    application_id: Optional[str] = Field(
        default=None, description="id of the ONE listed application this email is about, or null if unsure")
    confidence: float = Field(ge=0.0, le=1.0, description="0 to 1. Below 0.7 means unsure.")
    evidence: str = Field(
        default="", max_length=400,
        description="A short EXACT quote copied character-for-character from the email that proves the category")
