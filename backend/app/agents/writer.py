"""Cover Letter Writer: uses ONLY facts from the profile + the job. No tools, no web."""
from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable

from app.llm import FALLBACK_ERRORS, AllModelsFailed, make_chat_models
from app.logging_setup import get_logger

log = get_logger(__name__)

SYSTEM_PROMPT = """You write honest, specific cover letters (about 200-280 words).
Hard rules:
- Use ONLY facts from CANDIDATE FACTS and MATCH EVIDENCE. Never invent skills, numbers,
  companies, job titles, dates, links or achievements.
- Do NOT claim any skill listed under MISSING SKILLS. You may say you are keen to learn one of them.
- No phone numbers, emails, addresses or links.
- Plain text, no markdown. Start with "Dear Hiring Manager," and end with the candidate's name."""


def profile_facts(profile: dict[str, Any]) -> dict[str, Any]:
    """Only what the writer needs (privacy: no raw resume text, no contact details)."""
    return {k: profile.get(k) for k in ("name", "skills", "experience", "education", "projects")}


def _clean(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)  # some models show reasoning
    return text.strip()


def write_letter(
    profile: dict[str, Any],
    job: dict[str, Any],
    match: dict[str, Any],
    problems: list[str] | None = None,
    feedback: str | None = None,
    previous: str | None = None,
    llm: Runnable | None = None,
) -> str:
    evidence = [f"{m['skill']}: {m['evidence']}" for m in match.get("matched", [])]
    parts = [
        f"JOB: {job.get('title')} at {job.get('company') or 'the company'} ({job.get('location') or ''})",
        f"REQUIRED SKILLS: {', '.join(job.get('required_skills', []))}",
        "CANDIDATE FACTS:\n" + json.dumps(profile_facts(profile), ensure_ascii=False),
        "MATCH EVIDENCE:\n" + "\n".join(evidence),
        "MISSING SKILLS (do not claim): " + ", ".join(match.get("missing_required", []) + match.get("missing_nice", [])),
    ]
    if previous:
        parts.append("PREVIOUS DRAFT:\n" + previous)
    if problems:
        parts.append("FIX THESE REVIEWER PROBLEMS:\n- " + "\n- ".join(problems))
    if feedback:
        parts.append("CANDIDATE FEEDBACK (follow it unless it breaks the hard rules):\n" + feedback)
    messages = [SystemMessage(SYSTEM_PROMPT), HumanMessage("\n\n".join(parts))]
    # Manual fallback loop (instead of .with_fallbacks): an EMPTY answer is not an
    # exception, but we still want to try the next model when it happens.
    for i, model in enumerate([llm] if llm is not None else make_chat_models(temperature=0.4)):
        try:
            out = model.invoke(messages)
        except FALLBACK_ERRORS as e:
            log.warning("Writer model %d failed (%s), trying next", i, type(e).__name__)
            continue
        letter = _clean(out.content if isinstance(out.content, str) else str(out.content))
        if len(letter) >= 100:
            return letter
        log.warning("Writer model %d returned an empty letter, trying next", i)
    raise AllModelsFailed("All AI models are busy or returned empty letters. Please retry in a minute.")
