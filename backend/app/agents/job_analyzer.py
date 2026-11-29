"""Job Analyzer agent: job text (or URL) -> structured Job.

Job sources (Phase 1): pasted text, or a job page URL that we fetch ourselves.
LinkedIn / Naukri / Indeed are refused in code (their terms forbid scraping).
If a page cannot be fetched (e.g. needs JavaScript), we fall back to Groq's
built-in browser_search, at most MAX_SEARCHES_PER_JOB times, and keep the source URLs.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from html.parser import HTMLParser
from typing import Any, Callable, Sequence
from urllib.parse import urljoin, urlparse

import httpx
from langchain_core.messages import HumanMessage, SystemMessage

from app.llm import invoke_structured
from app.logging_setup import get_logger
from app.rag import contains_term, norm
from app.schemas import Job

log = get_logger(__name__)

MAX_JOB_CHARS = 15_000
MAX_DOWNLOAD_BYTES = 2_000_000
MAX_REDIRECTS = 5               # each hop is checked before it is requested
MIN_USEFUL_CHARS = 300          # less than this = page is probably rendered by JavaScript
MAX_SEARCHES_PER_JOB = 1        # code lock on tool calls
BLOCKED_DOMAINS = ("linkedin.com", "naukri.com", "indeed.com", "indeed.co.in")
SEARCH_MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")  # models that support browser_search

SYSTEM_PROMPT = """You extract a structured job posting from text.
Rules:
- Use ONLY what the posting says. Never guess missing details; use null or empty lists.
- required_skills = must-have skills. nice_to_have_skills = 'preferred', 'bonus', 'plus'.
- Write each skill as a short name copied from the posting (e.g. 'Python', 'Docker').
- Leave source_url and sources empty."""


class JobSourceError(ValueError):
    """The job could not be loaded from the given input."""


# ---------- URL safety ----------

def _is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip.version == 6 and ip.ipv4_mapped:   # ::ffff:127.0.0.1 is really 127.0.0.1
        ip = ip.ipv4_mapped
    return ip.is_global


def check_url(url: str) -> str:
    """Static checks on the URL text (no network): scheme, blocked sites, local IP literals."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise JobSourceError("Please give a full http(s) URL.")
    try:
        parsed.port  # raises ValueError for a malformed port
    except ValueError as e:
        raise JobSourceError("The URL has an invalid port.") from e
    host = parsed.hostname.lower()
    if any(host == d or host.endswith("." + d) for d in BLOCKED_DOMAINS):
        raise JobSourceError(
            f"{host} does not allow automated reading. Copy the job description text and paste it instead."
        )
    # do not let the app fetch your own machine / local network
    if host == "localhost":
        raise JobSourceError("Local addresses are not allowed.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None  # a normal domain name, not an IP
    if ip is not None and not _is_public(ip):
        raise JobSourceError("Local/private addresses are not allowed.")
    return url.strip()


def resolve_host(host: str, port: int) -> list[str]:
    """All IP addresses a host name resolves to (DNS)."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as e:
        raise JobSourceError(f"Could not find the website {host}.") from e
    return [info[4][0] for info in infos]


def check_resolved(url: str, resolve: Callable[[str, int], list[str]] = resolve_host) -> None:
    """SSRF lock: EVERY address the host resolves to must be public.

    check_url() only sees the text, so a public-looking name that points to 127.0.0.1 or
    192.168.x.x (or a numeric form like http://2130706433/) would slip through without this.
    """
    p = urlparse(url)
    port = p.port or (443 if p.scheme == "https" else 80)
    addresses = resolve(p.hostname or "", port)
    if not addresses:
        raise JobSourceError(f"Could not find the website {p.hostname}.")
    for a in addresses:
        if not _is_public(ipaddress.ip_address(a.split("%")[0])):   # drop an IPv6 zone id
            raise JobSourceError("This address points to a local/private network, which is not allowed.")


# ---------- HTML -> text ----------

class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip_depth += 1
        elif tag in ("p", "br", "li", "div", "h1", "h2", "h3", "h4", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _TextExtractor()
    p.feed(html)
    text = "".join(p.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def fetch_job_text(
    url: str,
    client: httpx.Client | None = None,
    resolve: Callable[[str, int], list[str]] = resolve_host,
) -> str:
    url = check_url(url)
    own = client is None
    client = client or httpx.Client(
        timeout=15, follow_redirects=False, headers={"User-Agent": "HireMate/0.1 (personal job assistant)"}
    )
    try:
        # Follow redirects by hand, so EVERY hop is checked BEFORE we request it
        # (httpx's automatic redirects would already have contacted a private address).
        for _ in range(MAX_REDIRECTS + 1):
            check_url(url)               # scheme, blocked sites, IP literals
            check_resolved(url, resolve)  # DNS: every address must be public
            r = client.get(url, follow_redirects=False)
            if not r.is_redirect:
                break
            location = r.headers.get("location")
            if not location:
                raise JobSourceError("The page redirected without a target address.")
            url = urljoin(str(r.url), location)
        else:
            raise JobSourceError(f"Too many redirects (more than {MAX_REDIRECTS}).")
        r.raise_for_status()
        body = r.content[:MAX_DOWNLOAD_BYTES].decode(r.encoding or "utf-8", errors="replace")
    except httpx.HTTPError as e:
        raise JobSourceError(f"Could not download the page ({type(e).__name__}).") from e
    finally:
        if own:
            client.close()
    return html_to_text(body) if "html" in r.headers.get("content-type", "html") else body


# ---------- browser_search fallback ----------

def clean_citations(text: str) -> str:
    """Remove Groq citation marks like 【3†L10-L20】."""
    return re.sub(r"【[^】]*】", "", text).strip()


def source_urls(message: Any) -> list[str]:
    """Real URLs the search tool visited, taken from message.executed_tools (not from model text)."""
    urls: list[str] = []
    for tool in getattr(message, "executed_tools", None) or []:
        for br in getattr(tool, "browser_results", None) or []:
            urls.append(br.url)
        sr = getattr(tool, "search_results", None)
        for res in (getattr(sr, "results", None) or []):
            if res.url:
                urls.append(res.url)
    return list(dict.fromkeys(u for u in urls if u))  # de-duplicate, keep order


def browser_search_job(url: str) -> tuple[str, list[str]]:
    """Ask a Groq model with the built-in browser_search tool to read the posting."""
    import groq

    from app.config import get_settings

    client = groq.Groq(api_key=get_settings().groq_api_key, max_retries=0)
    prompt = (f"Open this job posting and copy its full description, requirements and location: {url}\n"
              "Only report what the page says.")
    last_error: Exception | None = None
    for model in SEARCH_MODELS:  # same fallback idea as app/llm.py
        try:
            resp = client.chat.completions.create(
                model=model, messages=[{"role": "user", "content": prompt}],
                tools=[{"type": "browser_search"}], tool_choice="required",
            )
            msg = resp.choices[0].message
            return clean_citations(msg.content or ""), source_urls(msg)
        except (groq.RateLimitError, groq.InternalServerError, groq.APIConnectionError) as e:
            last_error = e
    raise JobSourceError("Web search is busy right now. Paste the job text instead.") from last_error


class SearchBudget:
    """Counts tool calls. Code lock: raise instead of searching too often."""

    def __init__(self, limit: int = MAX_SEARCHES_PER_JOB) -> None:
        self.limit, self.used = limit, 0

    def spend(self) -> None:
        if self.used >= self.limit:
            raise JobSourceError(f"Search limit reached ({self.limit}).")
        self.used += 1


def load_job_from_url(
    url: str,
    fetch: Callable[[str], str] = fetch_job_text,
    search: Callable[[str], tuple[str, list[str]]] = browser_search_job,
    budget: SearchBudget | None = None,
) -> tuple[str, list[str]]:
    """Returns (job_text, sources). Tries a direct download first, then one web search."""
    url = check_url(url)
    budget = budget or SearchBudget()
    try:
        text = fetch(url)
        if len(text) >= MIN_USEFUL_CHARS:
            return text, [url]
        log.info("Page text too short (%d chars), trying browser_search", len(text))
    except JobSourceError as e:
        log.info("Direct fetch failed: %s", e)
    budget.spend()
    text, sources = search(url)
    if len(text) < 50:
        raise JobSourceError("Could not read this job page. Paste the job text instead.")
    return text, sources or [url]


# ---------- the agent ----------

def analyze_job(
    job_text: str,
    models: Sequence[Any] | None = None,
    source_url: str | None = None,
    sources: list[str] | None = None,
) -> Job:
    if len(job_text.strip()) < 50:
        raise JobSourceError("The job description is too short. Paste the full text.")
    text = job_text[:MAX_JOB_CHARS]
    messages = [SystemMessage(SYSTEM_PROMPT), HumanMessage(f"JOB POSTING:\n{text}")]
    job = invoke_structured(Job, messages, models)

    # code lock: a skill the posting never mentions is removed. Whole-term match (same rule
    # as the Matcher), so "Go" is not "found" inside "Google" and "Java" not inside "JavaScript".
    t = norm(text)
    job.required_skills = [s for s in job.required_skills if contains_term(t, s)]
    job.nice_to_have_skills = [s for s in job.nice_to_have_skills if contains_term(t, s)]
    # provenance is set by code, never by the model
    job.source_url = source_url
    job.sources = list(sources or ([source_url] if source_url else []))
    log.info("Analyzed job: %d required, %d nice-to-have skills",
             len(job.required_skills), len(job.nice_to_have_skills))
    return job
