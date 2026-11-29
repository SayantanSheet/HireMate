from app import repository
from app.db import ensure_indexes
from app.schemas import Job, Profile


async def test_profile_upsert_roundtrip(test_db):
    await repository.save_profile(Profile(name="Asha", skills=["Python"]), db=test_db)
    await repository.save_profile(Profile(name="Asha", skills=["Python", "SQL"]), db=test_db)
    p = await repository.get_profile(db=test_db)
    assert p["id"] == "me" and p["skills"] == ["Python", "SQL"]
    assert await test_db.profiles.count_documents({}) == 1   # upsert, not duplicate


async def test_job_roundtrip_converts_objectid(test_db):
    job_id = await repository.save_job(Job(title="Backend Engineer"), "raw text", db=test_db)
    assert isinstance(job_id, str)
    job = await repository.get_job(job_id, db=test_db)
    assert job["id"] == job_id and job["title"] == "Backend Engineer"
    assert "created_at" in job
    jobs = await repository.list_jobs(db=test_db)
    assert "raw_text" not in jobs[0]   # list view does not send the big text


async def test_bad_job_id_returns_none(test_db):
    assert await repository.get_job("not-an-id", db=test_db) is None


async def test_indexes_created(test_db):
    await ensure_indexes(test_db)
    idx = await test_db.applications.index_information()
    assert any(v["key"] == [("status", 1)] for v in idx.values())
