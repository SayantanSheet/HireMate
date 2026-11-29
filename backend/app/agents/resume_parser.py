"""Resume Parser agent: PDF -> text -> structured Profile.

"Prompt is advice, code is the lock":
  - the PROMPT asks the model to extract only what is written;
  - the CODE (ground_profile) then deletes anything that is not actually in
    the resume text, so a hallucinated skill can never reach the database.
"""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, Sequence

from langchain_core.messages import HumanMessage, SystemMessage
from pypdf import PdfReader

from app.llm import invoke_structured
from app.logging_setup import get_logger
from app.schemas import Profile

log = get_logger(__name__)

MAX_RESUME_CHARS = 20_000  # code lock: cap what we send to the LLM (cost + privacy)

SYSTEM_PROMPT = """You extract a structured profile from a resume.
Rules:
- Copy ONLY information that is written in the resume. Never guess or add anything.
- Use the resume's own words for skills, job titles, companies and numbers.
- If a field is not in the resume, leave it null or empty.
- Do not invent links, dates, numbers or achievements."""


class ResumeError(ValueError):
    """The resume could not be read (bad file, scanned image, empty)."""


MAX_PDF_BYTES = 5_000_000


def read_pdf_text(path: str | Path) -> str:
    path = Path(path)
    if not path.exists() or path.suffix.lower() != ".pdf":
        raise ResumeError(f"Not a PDF file: {path.name}")
    return read_pdf_bytes(path.read_bytes())


def read_pdf_bytes(data: bytes) -> str:
    """Used by the API upload (no temp file on disk)."""
    if len(data) > MAX_PDF_BYTES:
        raise ResumeError("PDF is too large (max 5 MB).")
    if not data.startswith(b"%PDF"):
        raise ResumeError("This file is not a PDF.")
    try:
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception as e:  # pypdf raises many different error types
        raise ResumeError("Could not read the PDF. Is it a valid, non-encrypted PDF?") from e
    if not text.strip():
        raise ResumeError("The PDF has no selectable text (maybe a scanned image). Export it as a text PDF.")
    return text


# ---------- grounding: the code lock ----------

def _norm(s: str) -> str:
    """lower-case + collapse whitespace, so 'Machine\\n Learning' matches 'machine learning'."""
    return re.sub(r"\s+", " ", s).strip().lower()


def _in_text(value: str | None, text_norm: str) -> bool:
    return bool(value) and _norm(value) in text_norm


def _numbers(s: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", s))


def ground_profile(profile: Profile, resume_text: str) -> tuple[Profile, int]:
    """Remove items that do not appear in the resume. Returns (clean_profile, removed_count)."""
    t = _norm(resume_text)
    text_numbers = _numbers(resume_text)
    removed = 0

    def keep(items: list[Any], pred) -> list[Any]:
        nonlocal removed
        kept = [x for x in items if pred(x)]
        removed += len(items) - len(kept)
        return kept

    p = profile.model_copy(deep=True)
    if p.name and not _in_text(p.name, t):
        p.name, removed = None, removed + 1
    p.skills = keep(p.skills, lambda s: _in_text(s, t))
    p.experience = keep(p.experience, lambda e: _in_text(e.company, t))
    for e in p.experience:
        # an achievement whose numbers are not in the resume ("increased sales 40%") is dropped
        e.achievements = keep(e.achievements, lambda a: _numbers(a) <= text_numbers)
    p.education = keep(p.education, lambda ed: _in_text(ed.institution, t))
    p.projects = keep(p.projects, lambda pr: _in_text(pr.name, t))
    for pr in p.projects:
        pr.technologies = keep(pr.technologies, lambda s: _in_text(s, t))
        if pr.link and not _in_text(pr.link, t):
            pr.link, removed = None, removed + 1
    return p, removed


def parse_resume(resume_text: str, models: Sequence[Any] | None = None) -> Profile:
    """Text -> Profile. `models` lets tests pass a fake model."""
    if not resume_text.strip():
        raise ResumeError("Resume text is empty.")
    text = resume_text[:MAX_RESUME_CHARS]
    messages = [SystemMessage(SYSTEM_PROMPT), HumanMessage(f"RESUME:\n{text}")]
    raw = invoke_structured(Profile, messages, models)
    profile, removed = ground_profile(raw, text)
    # privacy: log counts only, never content
    log.info("Parsed resume: %d skills, %d jobs, removed %d ungrounded items",
             len(profile.skills), len(profile.experience), removed)
    return profile
