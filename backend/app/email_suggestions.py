"""'Check Gmail now': find emails about your applications and turn them into SUGGESTIONS.

  1. tracked applications (ready / applied / interview)  ->  company names + known sender domains
  2. ONE Gmail search: last 14 days, only mail that mentions those companies / comes from those
     domains (Gmail does the filtering; we never list your whole inbox)
  3. skip Gmail ids we already processed (dedupe)
  4. for each new email: CODE matches it to your applications; no match -> no AI call
  5. Email Classifier (no tools, structured output) -> decide() (code locks) -> maybe a suggestion
  6. store only: Gmail id, date, sender address/domain, subject, short snippet, classification
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import asdict, dataclass
from typing import Any, Callable
from urllib.parse import urlparse

from app.agents.email_classifier import (
    MAX_SNIPPET_CHARS, PUBLIC_EMAIL_DOMAINS, Candidate, EmailMessage, decide, looks_like_injection, match_candidates,
)
from app.gmail_reader import GmailReader
from app.llm import AllModelsFailed
from app.logging_setup import get_logger
from app.repository import UserData
from app.schemas import EmailClassification

log = get_logger(__name__)

SEARCH_DAYS = 14
MAX_MESSAGES = 25          # per check: keeps it quick and cheap on the free Groq tier
MAX_QUERY_TERMS = 40

# Job boards / applicant-tracking systems host MANY companies' job posts: their domain says
# nothing about which company an email is from, so it is never used for matching.
SHARED_HOST_DOMAINS = frozenset({
    "linkedin.com", "indeed.com", "glassdoor.com", "greenhouse.io", "lever.co", "myworkdayjobs.com",
    "workday.com", "smartrecruiters.com", "ashbyhq.com", "workable.com", "bamboohr.com", "jobvite.com",
    "icims.com", "naukri.com", "wellfound.com", "angel.co", "monster.com", "ziprecruiter.com",
    "recruitee.com", "teamtailor.com", "personio.de", "join.com", "stepstone.de", "otta.com",
})

Classify = Callable[[EmailMessage, list[Candidate]], EmailClassification]


@dataclass
class CheckReport:
    searched: int = 0          # messages Gmail returned for the query
    new: int = 0               # not processed before
    suggestions: int = 0       # new suggestions created
    no_match: int = 0          # new, but not about any tracked application (no AI call)
    not_suggested: int = 0     # classified, but the code locks said no
    failed: int = 0            # AI unavailable: left unprocessed, tried again next time
    tracked_applications: int = 0


def registrable_domain(host: str) -> str:
    """careers.acme.com -> acme.com (good enough for matching; not a full public-suffix parser)."""
    parts = host.lower().strip(".").split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "ac", "org", "net", "gov"):
        return ".".join(parts[-3:])    # acme.co.uk
    return ".".join(parts[-2:])


def application_domains(app: dict[str, Any]) -> list[str]:
    domains = set(app.get("known_sender_domains") or [])
    host = urlparse(app.get("source_url") or "").hostname
    if host:
        d = registrable_domain(host)
        if d not in SHARED_HOST_DOMAINS and d not in PUBLIC_EMAIL_DOMAINS:
            domains.add(d)
    return sorted(domains)


def to_candidates(apps: list[dict[str, Any]]) -> list[Candidate]:
    return [Candidate(application_id=str(a["_id"]), company=a.get("company"), title=a.get("title"),
                      status=a["status"], domains=application_domains(a)) for a in apps]


def _quote(term: str) -> str:
    """Gmail search operators can't be smuggled in through a company name."""
    return '"' + re.sub(r'["(){}\[\]:\\]', " ", term).strip() + '"'


def build_query(candidates: list[Candidate], days: int = SEARCH_DAYS) -> str | None:
    terms: list[str] = []
    for c in candidates:
        if c.company and len(c.company.strip()) >= 2:
            terms.append(_quote(c.company))
        terms += [f"from:{d}" for d in c.domains if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", d)]
    terms = list(dict.fromkeys(t for t in terms if t not in ('""',)))[:MAX_QUERY_TERMS]
    if not terms:
        return None
    return f"newer_than:{days}d -in:sent -in:drafts -in:chats ({' OR '.join(terms)})"


async def check_gmail(repo: UserData, reader: GmailReader, classify: Classify) -> CheckReport:
    report = CheckReport()
    candidates = to_candidates(await repo.tracked_applications())
    report.tracked_applications = len(candidates)
    query = build_query(candidates)
    if query is None:
        return report

    ids = await reader.search(query, MAX_MESSAGES)
    report.searched = len(ids)
    done = await repo.processed_gmail_ids(ids)
    for gmail_id in [i for i in ids if i not in done]:
        report.new += 1
        email = await reader.get(gmail_id)
        matched = match_candidates(email, candidates)
        if not matched:
            report.no_match += 1
            await repo.mark_processed(gmail_id, "no_match")
            continue
        try:
            result = await asyncio.to_thread(classify, email, matched)
        except AllModelsFailed as e:
            report.failed += 1          # not marked processed: the next check tries again
            log.warning("Email classification skipped: %s", e)
            continue
        decision = decide(result, matched, email)
        if decision.suggest:
            created = await repo.create_suggestion(suggestion_doc(email, result, decision))
            report.suggestions += int(created)
        else:
            report.not_suggested += 1
        await repo.mark_processed(gmail_id, decision.reason if not decision.suggest else "suggested")
    return report


def suggestion_doc(email: EmailMessage, result: EmailClassification, decision) -> dict[str, Any]:
    """Exactly the fields we keep. The email body is NOT here."""
    from bson import ObjectId
    return {
        "gmail_id": email.gmail_id,
        "application_id": ObjectId(decision.candidate.application_id),
        "company": decision.candidate.company,
        "title": decision.candidate.title,
        "from_status": decision.candidate.status,
        "to_status": decision.to_status,
        "category": result.category,
        "confidence": round(result.confidence, 2),
        "evidence": decision.evidence,
        "suspicious": looks_like_injection(email),
        "email": {
            "date": email.date,
            "sender_address": email.sender_address,
            "sender_domain": email.sender_domain,
            "subject": email.subject,
            "snippet": email.snippet[:MAX_SNIPPET_CHARS],
        },
    }


def domain_to_learn(suggestion: dict[str, Any]) -> str | None:
    """After you accept, remember the sender's domain for this application, but only when the
    domain clearly belongs to the company (acme.com for "Acme Corp"). Shared senders such as
    an applicant-tracking system's mail server would otherwise match every company using it."""
    domain = registrable_domain((suggestion.get("email") or {}).get("sender_domain") or "")
    if not domain or "." not in domain or domain in PUBLIC_EMAIL_DOMAINS or domain in SHARED_HOST_DOMAINS:
        return None
    words = [w for w in re.findall(r"[a-z0-9]+", (suggestion.get("company") or "").lower()) if len(w) >= 3]
    label = re.sub(r"[^a-z0-9]", "", domain.split(".")[0])
    return domain if words and words[0] in label else None


def report_dict(r: CheckReport) -> dict[str, int]:
    return asdict(r)
