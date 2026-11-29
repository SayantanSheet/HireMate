"""Reviewer: flags any claim in the letter that is not backed by the resume.

Two layers:
  1. CODE checks (always run, cannot be talked out of it):
     - numbers that are not in the resume/job text
     - links / emails that are not in the resume
     - sentences that claim a MISSING skill (unless they talk about learning it)
  2. LLM check (structured output: approved + problems) for softer claims.
approved = LLM approved AND no code problems.
"""
from __future__ import annotations

import json
import re
from typing import Any, Sequence

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.writer import profile_facts
from app.llm import AllModelsFailed, invoke_structured
from app.logging_setup import get_logger
from app.rag import contains_term, norm
from app.schemas import Review

log = get_logger(__name__)

LEARNING_WORDS = ("learn", "eager", "keen", "excited to", "explor", "grow", "familiariz", "pick up", "develop my")

SYSTEM_PROMPT = """You are a strict fact-checker for cover letters.
Compare the LETTER with the CANDIDATE FACTS. List every claim (skill, tool, number, company,
job title, degree, achievement) that is NOT supported by the facts. Generic enthusiasm
("I am excited about this role") is fine. Mentions of the hiring company and the job are fine.
approved = true only if there are no unsupported claims."""


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


def code_checks(letter: str, profile: dict[str, Any], job: dict[str, Any], match: dict[str, Any]) -> list[str]:
    source = " ".join([profile.get("resume_text") or "", json.dumps(profile_facts(profile)),
                       job.get("raw_text") or "", json.dumps({k: job.get(k) for k in ("title", "company", "location", "experience_needed")})])
    problems = []
    for n in sorted(_numbers(letter) - _numbers(source)):
        problems.append(f'The number "{n}" does not appear in your resume or the job post.')
    for link in re.findall(r"(https?://\S+|www\.\S+|\S+@\S+\.\w+)", letter):
        if link.rstrip(".,)") not in source:
            problems.append(f'The link/email "{link}" is not in your resume.')
    missing = match.get("missing_required", []) + match.get("missing_nice", [])
    for sentence in re.split(r"(?<=[.!?])\s+", letter):
        s = norm(sentence)
        for skill in missing:
            if contains_term(s, skill) and not any(w in s for w in LEARNING_WORDS):
                problems.append(f'Claims "{skill}", which is not in your resume: "{sentence.strip()[:150]}"')
    return problems


def review_letter(
    letter: str, profile: dict[str, Any], job: dict[str, Any], match: dict[str, Any],
    models: Sequence[Any] | None = None,
) -> Review:
    problems = code_checks(letter, profile, job, match)
    llm_ok = True
    try:
        msg = (f"CANDIDATE FACTS:\n{json.dumps(profile_facts(profile), ensure_ascii=False)}\n\n"
               f"JOB: {job.get('title')} at {job.get('company')}\n\nLETTER:\n{letter}")
        r = invoke_structured(Review, [SystemMessage(SYSTEM_PROMPT), HumanMessage(msg)], models)
        llm_ok = r.approved
        problems += [p for p in r.problems if p.strip()]
        if not llm_ok and not problems:
            problems.append("The fact-checker did not approve the letter but gave no reason.")
    except AllModelsFailed as e:
        log.warning("Reviewer LLM unavailable, code checks only: %s", e)
        problems.append("(AI fact-check was unavailable; only automatic checks were run. Read carefully.)")
        llm_ok = False
    approved = llm_ok and not problems
    log.info("Review: approved=%s problems=%d", approved, len(problems))
    return Review(approved=approved, problems=problems)
