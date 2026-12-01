"""API tests: real FastAPI app + test MongoDB, fake AI everywhere."""
import asyncio
import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pymongo import MongoClient

from app import db as dbmod
from app.graph import Deps, build_graph
from app.main import Services, create_app
from app.runner import AgentRunner
from app.schemas import Job, MatchJudgement, MatchResult, Profile, Review, Route, SkillEvidence
from app.sync_store import MongoStore
from tests.api_util import TEST_AUTH, api_client, signup
from tests.fakes import FakeEmbedder
from tests.mongo_util import SKIP_MSG, TIMEOUT_MS, check_test_db_name, mongo_test_uri
from tests.pdf_util import make_pdf
from tests.test_graph import GOOD, Scripted, writer

URI = mongo_test_uri()
DB = check_test_db_name("hiremate_api_test")


@pytest.fixture
async def client():
    if not URI:
        pytest.skip(SKIP_MSG)
    sync = MongoClient(URI, serverSelectionTimeoutMS=TIMEOUT_MS)
    try:
        sync.admin.command("ping")
    except Exception:
        pytest.skip(SKIP_MSG + " (could not connect)")
    sync.drop_database(DB)
    store = MongoStore(sync[DB])
    deps = Deps(save_application=store.save_application, save_match=store.save_match,
                models=[Scripted({Review: [Review(approved=True)], MatchJudgement: [MatchJudgement(tips=["a", "b", "c"])], Route: [Route(next="human")]})],
                writer_llm=writer(GOOD), embedder=FakeEmbedder())
    services = Services(
        parse_resume=lambda text: Profile(name="Asha Roy", skills=["Python", "FastAPI"]),
        analyze_job=lambda text, *a: Job(title="Backend Dev", company="Acme", required_skills=["Python", "Go"]),
        match=lambda p, j: MatchResult(score=50, matched=[SkillEvidence(skill="Python", evidence="Python")],
                                       missing_required=["Go"], tips=["a", "b", "c"]),
        runner_factory=lambda: AgentRunner(build_graph(deps, InMemorySaver())),
        persist_event=lambda t, e, s: sync[DB].runs.update_one(
            {"_id": t}, {"$push": {"events": e}, **({"$set": {"status": s}} if s else {})}),
    )
    app = create_app(services, URI, DB, auth_settings=TEST_AUTH)
    async with app.router.lifespan_context(app):
        async with api_client(app) as c:
            await signup(c)          # every data endpoint needs a logged-in user
            yield c
    sync.drop_database(DB)
    sync.close()


async def wait_for(c, thread_id, status, timeout=10):
    for _ in range(int(timeout / 0.1)):
        st = (await c.get(f"/api/runs/{thread_id}")).json()
        if st["status"] == status:
            return st
        await asyncio.sleep(0.1)
    raise AssertionError(f"status stayed {st['status']}")


async def test_full_flow(client):
    c = client
    assert (await c.get("/api/resume")).status_code == 404
    r = await c.post("/api/resume", files={"file": ("cv.pdf", make_pdf("Asha Roy. Python, FastAPI. Built an API for 200 users."), "application/pdf")})
    assert r.status_code == 200 and r.json()["name"] == "Asha Roy" and r.json()["id"] == "me"
    assert "resume_text" not in r.json()                      # raw text never sent to the browser

    r = await c.post("/api/jobs", json={"text": "Backend Dev at Acme. Python and Go required. " * 3})
    assert r.status_code == 201
    job = r.json()
    assert job["match_score"] == 50 and isinstance(job["id"], str)
    assert (await c.get("/api/jobs")).json()[0]["id"] == job["id"]

    r = await c.post(f"/api/jobs/{job['id']}/run")
    assert r.status_code == 202
    tid = r.json()["thread_id"]
    st = await wait_for(c, tid, "waiting_for_human")
    assert st["cover_letter"] == GOOD and st["review"]["approved"]

    # SSE replays the timeline and ends
    async with c.stream("GET", f"/api/runs/{tid}/stream") as resp:
        assert resp.headers["content-type"].startswith("text/event-stream")
        body = "".join([chunk async for chunk in resp.aiter_text()])
    datas = [json.loads(l[5:]) for l in body.splitlines() if l.startswith("data:")]
    assert [d.get("node") for d in datas if d.get("type") == "node"][:2] == ["supervisor", "writer"]

    assert (await c.post(f"/api/runs/{tid}/decision", json={"action": "feedback"})).status_code == 422
    assert (await c.post(f"/api/runs/{tid}/decision", json={"action": "approve"})).status_code == 202
    st = await wait_for(c, tid, "done")
    assert st["application_id"]
    assert (await c.post(f"/api/runs/{tid}/decision", json={"action": "approve"})).status_code == 409

    apps = (await c.get("/api/applications")).json()
    assert len(apps) == 1 and apps[0]["status"] == "ready"
    r = await c.patch(f"/api/applications/{apps[0]['id']}", json={"status": "applied"})
    assert r.json()["status"] == "applied"
    assert (await c.patch(f"/api/applications/{apps[0]['id']}", json={"status": "submitted"})).status_code == 422

    s = (await c.get("/api/stats")).json()
    assert s["applications_by_status"] == {"applied": 1} and s["jobs_count"] == 1
    assert s["has_profile"] and s["average_match_score"] == 50


async def test_validation_and_errors(client):
    c = client
    assert (await c.post("/api/jobs", json={})).status_code == 422
    assert (await c.post("/api/jobs", json={"url": "https://www.linkedin.com/jobs/1"})).status_code == 400
    r = await c.post("/api/resume", files={"file": ("cv.pdf", b"not a pdf", "application/pdf")})
    assert r.status_code == 400 and "not a PDF" in r.json()["detail"]
    assert (await c.get("/api/jobs/nope")).status_code == 404
    assert (await c.get("/api/runs/nope")).status_code == 404
