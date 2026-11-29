import pytest

from app.agents.job_analyzer import (
    JobSourceError, SearchBudget, analyze_job, check_url, clean_citations,
    html_to_text, load_job_from_url, source_urls,
)
from app.schemas import Job

JD = """Backend Engineer at Acme, Bengaluru (Hybrid)
Requirements: 2+ years of Python, FastAPI and MongoDB.
Nice to have: Docker, Kubernetes. We build APIs for hiring teams."""


def test_analyze_job_structured_and_grounded(fake_llm):
    llm = fake_llm(Job(title="Backend Engineer", company="Acme",
                       required_skills=["Python", "FastAPI", "Rust"],   # Rust not in posting
                       nice_to_have_skills=["Docker"],
                       source_url="https://invented.example"))        # model must not set this
    job = analyze_job(JD, models=[llm], source_url="https://acme.com/jobs/1")
    assert job.required_skills == ["Python", "FastAPI"]
    assert job.source_url == "https://acme.com/jobs/1"
    assert job.sources == ["https://acme.com/jobs/1"]


def test_too_short_text_rejected(fake_llm):
    with pytest.raises(JobSourceError):
        analyze_job("Python dev", models=[fake_llm(Job(title="x"))])


@pytest.mark.parametrize("url", [
    "https://www.linkedin.com/jobs/view/123",
    "https://naukri.com/job-listings-x",
    "https://in.indeed.com/viewjob?jk=1",
    "http://localhost:8000/admin",
    "http://192.168.1.1/",
    "ftp://example.com/job",
])
def test_blocked_urls(url):
    with pytest.raises(JobSourceError):
        check_url(url)


def test_html_to_text_removes_scripts():
    html = "<html><head><title>t</title></head><body><script>var a=1</script>" \
           "<h1>Backend Engineer</h1><p>Python &amp; FastAPI</p></body></html>"
    text = html_to_text(html)
    assert "var a" not in text
    assert "Backend Engineer" in text and "Python & FastAPI" in text


def test_clean_citations():
    assert clean_citations("Needs Python【3†L10-L20】.") == "Needs Python."


def test_source_urls_from_executed_tools():
    class R:  # tiny stand-ins for Groq response objects
        def __init__(self, **kw): self.__dict__.update(kw)
    msg = R(executed_tools=[R(browser_results=[R(url="https://a.com"), R(url="https://a.com")],
                              search_results=R(results=[R(url="https://b.com")]))])
    assert source_urls(msg) == ["https://a.com", "https://b.com"]


def test_url_uses_direct_fetch_first():
    searched = []
    text, sources = load_job_from_url(
        "https://acme.com/jobs/1",
        fetch=lambda u: JD * 5,
        search=lambda u: searched.append(u) or ("", []),
    )
    assert sources == ["https://acme.com/jobs/1"] and searched == []


def test_falls_back_to_search_and_respects_budget():
    budget = SearchBudget(limit=1)
    fetch_fails = lambda u: (_ for _ in ()).throw(JobSourceError("403"))
    search = lambda u: (JD, ["https://acme.com/jobs/1", "https://acme.com/about"])
    text, sources = load_job_from_url("https://acme.com/jobs/1", fetch_fails, search, budget)
    assert text == JD and len(sources) == 2 and budget.used == 1
    with pytest.raises(JobSourceError, match="Search limit"):   # 2nd search is blocked by code
        load_job_from_url("https://acme.com/jobs/2", fetch_fails, search, budget)


def test_skill_grounding_is_whole_word(fake_llm):
    """Issue: plain substring matching kept 'Go' (inside 'Google') and 'Java' (inside 'JavaScript')."""
    text = ("Frontend Engineer at Acme. You will build JavaScript apps on Google Cloud "
            "with Python services and C++ tooling. Experience with Node.js is a plus.")
    llm = fake_llm(Job(title="Frontend Engineer", required_skills=["Go", "Java", "Python", "C++"],
                       nice_to_have_skills=["Node.js", "Rust"]))
    job = analyze_job(text, models=[llm])
    assert job.required_skills == ["Python", "C++"]
    assert job.nice_to_have_skills == ["Node.js"]


@pytest.mark.parametrize("addresses", [
    ["10.0.0.5"], ["127.0.0.1"], ["169.254.169.254"], ["::1"], ["::ffff:127.0.0.1"],
    ["93.184.216.34", "192.168.1.20"],          # ANY private answer blocks the URL
])
def test_dns_to_private_address_is_blocked(addresses):
    """Issue: a public-looking host name that resolves to a private IP passed check_url()."""
    from app.agents.job_analyzer import check_resolved
    with pytest.raises(JobSourceError, match="private"):
        check_resolved("https://jobs.example.com/1", resolve=lambda host, port: addresses)


def test_dns_public_address_is_allowed():
    from app.agents.job_analyzer import check_resolved
    check_resolved("https://jobs.example.com/1", resolve=lambda host, port: ["93.184.216.34"])


def test_numeric_host_alias_for_localhost_is_blocked():
    """'2130706433' is 127.0.0.1 written as one number; only the resolver sees that."""
    from app.agents.job_analyzer import check_resolved
    with pytest.raises(JobSourceError):
        check_resolved(check_url("http://2130706433/admin"))


def _fake_dns(host, port):
    return {"jobs.example.com": ["93.184.216.34"], "internal.example.com": ["192.168.0.10"]}[host]


def test_redirect_to_private_address_is_blocked_before_request():
    """Issue: redirects were followed automatically and only the FINAL URL was checked,
    so the private hop had already been requested. Now each hop is checked first."""
    import httpx
    from app.agents.job_analyzer import fetch_job_text
    requested = []

    def handler(request):
        requested.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://internal.example.com/admin"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(JobSourceError, match="private"):
            fetch_job_text("https://jobs.example.com/1", client=client, resolve=_fake_dns)
    assert requested == ["https://jobs.example.com/1"]      # the private hop was never contacted


def test_safe_redirect_is_followed_and_loops_are_capped():
    import httpx
    from app.agents.job_analyzer import MAX_REDIRECTS, fetch_job_text

    def handler(request):
        if request.url.path == "/old":
            return httpx.Response(301, headers={"location": "/careers/1"})   # relative redirect
        if request.url.path == "/loop":
            return httpx.Response(302, headers={"location": "/loop"})
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<p>Backend Engineer</p>")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert fetch_job_text("https://jobs.example.com/old", client=client, resolve=_fake_dns) == "Backend Engineer"
        with pytest.raises(JobSourceError, match=f"more than {MAX_REDIRECTS}"):
            fetch_job_text("https://jobs.example.com/loop", client=client, resolve=_fake_dns)
