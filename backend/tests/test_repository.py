from bson import ObjectId

from app.db import ensure_indexes
from app.repository import UserData
from app.schemas import Job, MatchResult, Profile


def two_users(db):
    return UserData(ObjectId(), db), UserData(ObjectId(), db)


async def test_profile_upsert_roundtrip(test_db):
    me, _ = two_users(test_db)
    await me.save_profile(Profile(name="Asha", skills=["Python"]))
    await me.save_profile(Profile(name="Asha", skills=["Python", "SQL"]))
    p = await me.get_profile()
    assert p["skills"] == ["Python", "SQL"] and "user_id" not in p   # owner id is never sent out
    assert await test_db.profiles.count_documents({}) == 1   # upsert, not duplicate


async def test_job_roundtrip_converts_objectid(test_db):
    me, _ = two_users(test_db)
    job_id = await me.save_job(Job(title="Backend Engineer"), "raw text")
    assert isinstance(job_id, str)
    job = await me.get_job(job_id)
    assert job["id"] == job_id and job["title"] == "Backend Engineer"
    assert "created_at" in job
    jobs = await me.list_jobs()
    assert "raw_text" not in jobs[0]   # list view does not send the big text


async def test_bad_job_id_returns_none(test_db):
    me, _ = two_users(test_db)
    assert await me.get_job("not-an-id") is None


async def test_users_never_see_each_others_data(test_db):
    a, b = two_users(test_db)
    await a.save_profile(Profile(name="A"))
    await b.save_profile(Profile(name="B"))
    job_id = await a.save_job(Job(title="A's job"), "raw")
    await a.create_run("thread-a", job_id)
    app_id = (await test_db.applications.insert_one({"user_id": a.user_id, "status": "ready"})).inserted_id

    assert (await a.get_profile())["name"] == "A" and (await b.get_profile())["name"] == "B"
    assert await b.get_job(job_id) is None and await b.list_jobs() == []
    assert await b.get_run("thread-a") is None and await b.run_ids() == []
    assert await b.list_applications() == []
    assert await b.update_application_status(str(app_id), "offer") is None
    assert not await b.save_match(job_id, MatchResult(score=99))
    assert (await test_db.applications.find_one({"_id": app_id}))["status"] == "ready"   # unchanged
    assert (await a.get_job(job_id)).get("match_score") is None
    s = await b.stats()
    assert s["jobs_count"] == 0 and s["applications_by_status"] == {} and s["profile_name"] == "B"


async def test_status_history_records_the_source(test_db):
    me, _ = two_users(test_db)
    app_id = (await test_db.applications.insert_one({"user_id": me.user_id, "status": "ready"})).inserted_id
    doc = await me.update_application_status(str(app_id), "applied")
    assert doc["status"] == "applied" and doc["status_history"][-1]["source"] == "manual"


async def test_delete_all_removes_only_my_data(test_db):
    a, b = two_users(test_db)
    for u, t in ((a, "ta"), (b, "tb")):
        await u.save_profile(Profile(name="x"))
        job_id = await u.save_job(Job(title="j"), "raw")
        await u.create_run(t, job_id)
        await test_db.applications.insert_one({"user_id": u.user_id, "thread_id": t, "status": "ready"})
        await test_db.checkpoints.insert_one({"thread_id": t})
        await test_db.checkpoint_writes.insert_one({"thread_id": t})
    deleted = await a.delete_all()
    assert deleted == {"checkpoints": 1, "checkpoint_writes": 1, "profiles": 1, "jobs": 1, "runs": 1,
                       "applications": 1, "gmail_connections": 0, "oauth_states": 0,
                       "suggestions": 0, "processed_emails": 0}
    for name in ("profiles", "jobs", "runs", "applications"):
        assert await test_db[name].count_documents({"user_id": a.user_id}) == 0
        assert await test_db[name].count_documents({"user_id": b.user_id}) == 1
    assert await test_db.checkpoints.count_documents({"thread_id": "tb"}) == 1


async def test_indexes_start_with_user_id(test_db):
    await ensure_indexes(test_db)
    for name in ("profiles", "jobs", "runs", "applications"):
        keys = [v["key"] for k, v in (await test_db[name].index_information()).items() if k != "_id_"]
        data_keys = [k for k in keys if k != [("thread_id", 1)]]
        assert data_keys and all(k[0][0] == "user_id" for k in data_keys), (name, keys)
    profile_idx = await test_db.profiles.index_information()
    assert any(v.get("unique") for v in profile_idx.values())   # one profile per user
