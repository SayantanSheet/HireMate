"""All MongoDB reads/writes in one place (the "repository" pattern).

Agents never talk to MongoDB directly; they return pydantic objects and
this module stores them. That keeps agents easy to test.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.asynchronous.database import AsyncDatabase

from app.db import get_db
from app.schemas import Job, MatchResult, Profile

PROFILE_ID = "me"  # single-user app: one profile document


def _now() -> datetime:
    return datetime.now(timezone.utc)


def to_api(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """MongoDB `_id` (ObjectId) -> `id` (str), because JSON has no ObjectId type."""
    if doc is None:
        return None
    out = dict(doc)
    out["id"] = str(out.pop("_id"))
    return out


async def save_profile(profile: Profile, resume_text: str | None = None,
                       db: AsyncDatabase | None = None) -> str:
    """resume_text (raw PDF text) is kept in YOUR database so the Matcher can search it."""
    db = db if db is not None else get_db()
    now = _now()
    fields = {**profile.model_dump(), "updated_at": now}
    if resume_text is not None:
        fields["resume_text"] = resume_text
    await db.profiles.update_one(
        {"_id": PROFILE_ID},
        {"$set": fields, "$setOnInsert": {"created_at": now}},
        upsert=True,  # insert the first time, replace fields afterwards
    )
    return PROFILE_ID


async def get_profile(with_text: bool = False, db: AsyncDatabase | None = None) -> dict[str, Any] | None:
    """By default the big raw resume text is left out (the API/UI does not need it)."""
    db = db if db is not None else get_db()
    projection = None if with_text else {"resume_text": 0}
    return to_api(await db.profiles.find_one({"_id": PROFILE_ID}, projection))


async def save_job(job: Job, raw_text: str, db: AsyncDatabase | None = None) -> str:
    db = db if db is not None else get_db()
    doc = {**job.model_dump(), "raw_text": raw_text, "created_at": _now()}
    result = await db.jobs.insert_one(doc)
    return str(result.inserted_id)


async def get_job(job_id: str, db: AsyncDatabase | None = None) -> dict[str, Any] | None:
    db = db if db is not None else get_db()
    try:
        oid = ObjectId(job_id)
    except (InvalidId, TypeError):
        return None
    return to_api(await db.jobs.find_one({"_id": oid}))


async def list_jobs(limit: int = 50, db: AsyncDatabase | None = None) -> list[dict[str, Any]]:
    db = db if db is not None else get_db()
    cursor = db.jobs.find({}, {"raw_text": 0}).sort("created_at", -1).limit(limit)
    return [to_api(d) async for d in cursor]


async def save_match(job_id: str, match: MatchResult, db: AsyncDatabase | None = None) -> None:
    """The match is stored inside the job document (one job -> one current match)."""
    db = db if db is not None else get_db()
    await db.jobs.update_one(
        {"_id": ObjectId(job_id)},
        {"$set": {"match": match.model_dump(), "match_score": match.score, "matched_at": _now()}},
    )


# ---------------- Phase 4/6: runs, applications, stats ----------------

async def create_run(thread_id: str, job_id: str, db: AsyncDatabase | None = None) -> None:
    db = db if db is not None else get_db()
    now = _now()
    await db.runs.insert_one({"_id": thread_id, "job_id": job_id, "status": "running",
                              "events": [], "created_at": now, "updated_at": now})


async def get_run(thread_id: str, db: AsyncDatabase | None = None) -> dict[str, Any] | None:
    db = db if db is not None else get_db()
    return await db.runs.find_one({"_id": thread_id})


async def list_applications(db: AsyncDatabase | None = None) -> list[dict[str, Any]]:
    db = db if db is not None else get_db()
    return [to_api(d) async for d in db.applications.find({}).sort("updated_at", -1)]


async def update_application_status(app_id: str, status: str, db: AsyncDatabase | None = None) -> dict[str, Any] | None:
    db = db if db is not None else get_db()
    try:
        oid = ObjectId(app_id)
    except (InvalidId, TypeError):
        return None
    now = _now()
    doc = await db.applications.find_one_and_update(
        {"_id": oid},
        {"$set": {"status": status, "updated_at": now},
         "$push": {"status_history": {"status": status, "at": now}}},
        return_document=True,
    )
    return to_api(doc)


async def stats(db: AsyncDatabase | None = None) -> dict[str, Any]:
    """Dashboard numbers, computed inside MongoDB with aggregation pipelines."""
    db = db if db is not None else get_db()
    by_status = {d["_id"]: d["count"] async for d in await db.applications.aggregate([
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ])}
    avg = [d async for d in await db.jobs.aggregate([
        {"$match": {"match_score": {"$type": "number"}}},
        {"$group": {"_id": None, "avg": {"$avg": "$match_score"}}},
    ])]
    profile = await db.profiles.find_one({"_id": PROFILE_ID}, {"name": 1, "skills": 1})
    return {
        "has_profile": profile is not None,
        "profile_name": (profile or {}).get("name"),
        "skills_count": len((profile or {}).get("skills", [])),
        "jobs_count": await db.jobs.count_documents({}),
        "applications_by_status": by_status,
        "average_match_score": round(avg[0]["avg"], 1) if avg else None,
    }
