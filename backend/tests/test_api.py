"""API tests: real FastAPI app + test MongoDB, fake AI everywhere."""
import asyncio
import json

import pytest
from bson import ObjectId
from langgraph.checkpoint.memory import InMemorySaver
from pymongo import MongoClient

from app import db as dbmod
from app.graph import Deps, build_graph
from app.main import Services, create_app
from app.runner import AgentRunner
from app.schemas import Job, MatchJudgement, MatchResult, Profile, Review, Route, SkillEvidence
from app.sync_store import MongoStore
from tests.api_util import PASSWORD, TEST_AUTH, api_client, signup
from tests.fakes import FakeEmbedder
from tests.mongo_util import SKIP_MSG, TIMEOUT_MS, check_test_db_name, mongo_test_uri
from tests.pdf_util import make_pdf
from tests.test_graph import GOOD, Scripted, writer

URI = mongo_test_uri()
DB = check_test_db_name("hiremate_api_test")


@pytest.fixture
async def app():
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
    application = create_app(services, URI, DB, auth_settings=TEST_AUTH, gmail_settings=None)
    application.state.test_db = sync[DB]
    async with application.router.lifespan_context(application):
        yield application
    sync.drop_database(DB)
    sync.close()


@pytest.fixture
async def client(app):
    async with api_client(app) as c:
        await signup(c)          # every data endpoint needs a logged-in user
        yield c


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
    assert r.status_code == 200 and r.json()["name"] == "Asha Roy" and r.json()["id"]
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


# ---------------- Phase B: every user sees only their own data ----------------

async def _finished_run(c):
    """Resume + job + one approved run -> (job_id, thread_id, application_id)."""
    await c.post("/api/resume", files={"file": ("cv.pdf", make_pdf("Asha Roy. Python, FastAPI."), "application/pdf")})
    job = (await c.post("/api/jobs", json={"text": "Backend Dev at Acme. Python and Go required. " * 3})).json()
    tid = (await c.post(f"/api/jobs/{job['id']}/run")).json()["thread_id"]
    await wait_for(c, tid, "waiting_for_human")
    await c.post(f"/api/runs/{tid}/decision", json={"action": "approve"})
    st = await wait_for(c, tid, "done")
    return job["id"], tid, st["application_id"]


async def test_user_b_can_never_touch_user_a_data(app, client):
    a = client
    job_id, tid, app_id = await _finished_run(a)
    # a second run of A's, left waiting, so "decision" has something to decide
    tid_waiting = (await a.post(f"/api/jobs/{job_id}/run")).json()["thread_id"]
    await wait_for(a, tid_waiting, "waiting_for_human")
    a_before = {"jobs": (await a.get("/api/jobs")).json(), "apps": (await a.get("/api/applications")).json(),
                "profile": (await a.get("/api/resume")).json()}

    async with api_client(app) as b:
        await signup(b, "bob@example.com")
        # lists are empty, not A's
        assert (await b.get("/api/jobs")).json() == []
        assert (await b.get("/api/applications")).json() == []
        s = (await b.get("/api/stats")).json()
        assert s == {"has_profile": False, "profile_name": None, "skills_count": 0, "jobs_count": 0,
                     "applications_by_status": {}, "average_match_score": None}
        assert (await b.get("/api/resume")).status_code == 404
        assert (await b.put("/api/resume", json={"name": "Bob"})).status_code == 404   # no profile of his own
        # A's items look like they don't exist: 404, never 403
        not_found = [
            await b.get(f"/api/jobs/{job_id}"),
            await b.post(f"/api/jobs/{job_id}/match"),
            await b.post(f"/api/jobs/{job_id}/run"),
            await b.get(f"/api/runs/{tid}"),
            await b.get(f"/api/runs/{tid}/stream"),
            await b.post(f"/api/runs/{tid_waiting}/decision", json={"action": "approve"}),
            await b.post(f"/api/runs/{tid}/retry"),
            await b.patch(f"/api/applications/{app_id}", json={"status": "offer"}),
        ]
        assert [r.status_code for r in not_found] == [404] * len(not_found)
        assert all(r.json()["detail"] in ("Job not found.", "Run not found.", "Application not found.",
                                          "Need a saved resume and job.") for r in not_found)
        # even with his own resume, Bob still cannot use A's job
        await b.post("/api/resume", files={"file": ("cv.pdf", make_pdf("Bob. Python."), "application/pdf")})
        assert (await b.post(f"/api/jobs/{job_id}/run")).status_code == 404
        assert (await b.post(f"/api/jobs/{job_id}/match")).status_code == 404

    # nothing of A's changed, and A's waiting run is still waiting for A
    assert (await a.get("/api/jobs")).json() == a_before["jobs"]
    assert (await a.get("/api/applications")).json() == a_before["apps"]
    assert (await a.get("/api/resume")).json() == a_before["profile"]
    assert (await a.get(f"/api/runs/{tid_waiting}")).json()["status"] == "waiting_for_human"
    assert (await a.get("/api/stats")).json()["jobs_count"] == 1


async def test_owner_is_stored_on_everything(app, client):
    job_id, tid, app_id = await _finished_run(client)
    me = (await client.get("/api/auth/me")).json()
    db = app.state.test_db
    uid = ObjectId(me["id"])
    assert db.profiles.find_one({"user_id": uid})
    assert db.jobs.find_one({"_id": ObjectId(job_id)})["user_id"] == uid
    assert db.runs.find_one({"_id": tid})["user_id"] == uid
    assert db.applications.find_one({"_id": ObjectId(app_id)})["user_id"] == uid
    assert "user_id" not in (await client.get(f"/api/jobs/{job_id}")).json()   # never sent to the browser


async def test_delete_account_removes_everything_and_logs_out(app, client):
    await _finished_run(client)
    db = app.state.test_db
    me = (await client.get("/api/auth/me")).json()
    async with api_client(app) as b:                  # Bob's data must survive
        await signup(b, "bob@example.com")
        await b.post("/api/jobs", json={"text": "Data Engineer at Beta. SQL required. " * 3})

        r = await client.request("DELETE", "/api/account", json={"password": "wrong-password"})
        assert r.status_code == 403
        assert (await client.request("DELETE", "/api/account", json={"password": PASSWORD})).status_code == 204

        assert (await client.get("/api/auth/me")).status_code == 401
        uid = ObjectId(me["id"])
        assert db.users.find_one({"_id": uid}) is None
        for name in ("profiles", "jobs", "runs", "applications"):
            assert db[name].count_documents({"user_id": uid}) == 0, name
        assert len((await b.get("/api/jobs")).json()) == 1
        # the email can be used again for a fresh, empty account
        async with api_client(app) as again:
            await signup(again)
            assert (await again.get("/api/jobs")).json() == []
