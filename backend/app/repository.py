"""All MongoDB reads/writes in one place (the "repository" pattern).

Agents never talk to MongoDB directly; they return pydantic objects and
this module stores them. That keeps agents easy to test.

Multi-user rule (enforced HERE, nowhere else):
  A user's data (profile, jobs, runs, applications) is only reachable through
  `UserData(user_id)`. Every query it runs goes through `_q()`, which always adds
  `user_id`. Endpoints receive a UserData for the logged-in user and have no other way
  to touch those collections, so no endpoint can "forget" the filter.
  Another user's item simply looks like "not found" (the API returns 404, not 403),
  which also hides whether it exists.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.db import OAUTH_STATE_TTL_S, get_db
from app.schemas import Job, MatchResult, Profile

# everything owned by a user (all deleted with the account)
USER_COLLECTIONS = ("profiles", "jobs", "runs", "applications", "gmail_connections", "oauth_states")

CHECKPOINT_COLLECTIONS = ("checkpoints", "checkpoint_writes")      # LangGraph MongoDBSaver


def _now() -> datetime:
    return datetime.now(timezone.utc)


def to_api(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """MongoDB `_id` (ObjectId) -> `id` (str), because JSON has no ObjectId type.
    `user_id` is internal and never sent to the browser."""
    if doc is None:
        return None
    out = {k: v for k, v in doc.items() if k != "user_id"}
    out["id"] = str(out.pop("_id"))
    return out


def _oid(value: Any) -> ObjectId | None:
    if isinstance(value, ObjectId):
        return value
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        return None


class UserData:
    """One user's data. Create it with the logged-in user's id; it can never see anyone else's."""

    def __init__(self, user_id: ObjectId | str, db: AsyncDatabase | None = None) -> None:
        oid = _oid(user_id)
        if oid is None:
            raise ValueError("UserData needs a valid user id.")
        self.user_id = oid
        self.db = db if db is not None else get_db()

    def _q(self, **extra: Any) -> dict[str, Any]:
        """THE ownership filter. Every read, update and delete below uses it."""
        return {**extra, "user_id": self.user_id}

    # ---------- profile (one per user) ----------

    async def save_profile(self, profile: Profile, resume_text: str | None = None) -> None:
        """resume_text (raw PDF text) is kept in YOUR database so the Matcher can search it."""
        now = _now()
        fields = {**profile.model_dump(), "updated_at": now}
        if resume_text is not None:
            fields["resume_text"] = resume_text
        await self.db.profiles.update_one(
            self._q(),
            {"$set": fields, "$setOnInsert": {"created_at": now}},
            upsert=True,  # insert the first time (with user_id from the filter), update afterwards
        )

    async def get_profile(self, with_text: bool = False) -> dict[str, Any] | None:
        """By default the big raw resume text is left out (the API/UI does not need it)."""
        projection = None if with_text else {"resume_text": 0}
        return to_api(await self.db.profiles.find_one(self._q(), projection))

    # ---------- jobs ----------

    async def save_job(self, job: Job, raw_text: str) -> str:
        doc = {**job.model_dump(), "raw_text": raw_text, "created_at": _now(), "user_id": self.user_id}
        result = await self.db.jobs.insert_one(doc)
        return str(result.inserted_id)

    async def get_job(self, job_id: str) -> dict[str, Any] | None:
        oid = _oid(job_id)
        return to_api(await self.db.jobs.find_one(self._q(_id=oid))) if oid else None

    async def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        cursor = self.db.jobs.find(self._q(), {"raw_text": 0}).sort("created_at", -1).limit(limit)
        return [to_api(d) async for d in cursor]

    async def save_match(self, job_id: str, match: MatchResult) -> bool:
        """The match is stored inside the job document (one job -> one current match)."""
        oid = _oid(job_id)
        if oid is None:
            return False
        res = await self.db.jobs.update_one(
            self._q(_id=oid),
            {"$set": {"match": match.model_dump(), "match_score": match.score, "matched_at": _now()}},
        )
        return res.matched_count == 1

    # ---------- agent runs ----------

    async def create_run(self, thread_id: str, job_id: str) -> None:
        now = _now()
        await self.db.runs.insert_one({"_id": thread_id, "job_id": job_id, "status": "running", "events": [],
                                       "created_at": now, "updated_at": now, "user_id": self.user_id})

    async def get_run(self, thread_id: str) -> dict[str, Any] | None:
        """None if the run does not exist OR belongs to someone else (the caller answers 404)."""
        return await self.db.runs.find_one(self._q(_id=thread_id))

    async def run_ids(self) -> list[str]:
        return [d["_id"] async for d in self.db.runs.find(self._q(), {"_id": 1})]

    # ---------- applications (tracker) ----------

    async def list_applications(self) -> list[dict[str, Any]]:
        return [to_api(d) async for d in self.db.applications.find(self._q()).sort("updated_at", -1)]

    async def update_application_status(self, app_id: str, status: str,
                                        source: str = "manual") -> dict[str, Any] | None:
        oid = _oid(app_id)
        if oid is None:
            return None
        now = _now()
        doc = await self.db.applications.find_one_and_update(
            self._q(_id=oid),
            {"$set": {"status": status, "updated_at": now},
             "$push": {"status_history": {"status": status, "at": now, "source": source}}},
            return_document=ReturnDocument.AFTER,
        )
        return to_api(doc)

    # ---------- dashboard ----------

    async def stats(self) -> dict[str, Any]:
        """Dashboard numbers, computed inside MongoDB. Each pipeline STARTS with the user filter,
        so it uses the {user_id, ...} indexes and never sees other users' documents."""
        by_status = {d["_id"]: d["count"] async for d in await self.db.applications.aggregate([
            {"$match": self._q()},
            {"$group": {"_id": "$status", "count": {"$sum": 1}}},
        ])}
        avg = [d async for d in await self.db.jobs.aggregate([
            {"$match": self._q(match_score={"$type": "number"})},
            {"$group": {"_id": None, "avg": {"$avg": "$match_score"}}},
        ])]
        profile = await self.db.profiles.find_one(self._q(), {"name": 1, "skills": 1})
        return {
            "has_profile": profile is not None,
            "profile_name": (profile or {}).get("name"),
            "skills_count": len((profile or {}).get("skills", [])),
            "jobs_count": await self.db.jobs.count_documents(self._q()),
            "applications_by_status": by_status,
            "average_match_score": round(avg[0]["avg"], 1) if avg else None,
        }

    # ---------- Gmail connection (Phase C) ----------
    # Only the ENCRYPTED refresh token is stored (app/gmail_oauth.py encrypts it). Access tokens
    # are short-lived and never stored.

    async def save_oauth_state(self, state_hash: str, code_verifier: str) -> None:
        """One pending "Connect Gmail" attempt. We keep a hash of `state`, not the value itself."""
        await self.db.oauth_states.insert_one({"_id": state_hash, "code_verifier": code_verifier,
                                               "created_at": _now(), "user_id": self.user_id})

    async def pop_oauth_state(self, state_hash: str) -> dict[str, Any] | None:
        """Single use: found AND deleted in one step. Must belong to this user and be recent."""
        since = datetime.fromtimestamp(_now().timestamp() - OAUTH_STATE_TTL_S, tz=timezone.utc)
        return await self.db.oauth_states.find_one_and_delete(self._q(_id=state_hash, created_at={"$gte": since}))

    async def save_gmail_connection(self, email: str, refresh_token_enc: str, scope: str) -> None:
        now = _now()
        await self.db.gmail_connections.update_one(
            self._q(),
            {"$set": {"email": email, "refresh_token_enc": refresh_token_enc, "scope": scope, "connected_at": now}},
            upsert=True,
        )

    async def get_gmail_connection(self) -> dict[str, Any] | None:
        return await self.db.gmail_connections.find_one(self._q())

    async def delete_gmail_connection(self) -> bool:
        return (await self.db.gmail_connections.delete_one(self._q())).deleted_count == 1

    # ---------- delete everything ----------

    async def delete_all(self) -> dict[str, int]:
        """Profile, jobs, runs, applications and the graph checkpoints of this user's runs.
        The user document itself is deleted separately (last), by delete_user()."""
        threads = await self.run_ids()
        deleted: dict[str, int] = {}
        for name in CHECKPOINT_COLLECTIONS:   # checkpoints have no user_id: match by this user's thread ids
            res = await self.db[name].delete_many({"thread_id": {"$in": threads}}) if threads else None
            deleted[name] = res.deleted_count if res else 0
        for name in USER_COLLECTIONS:
            deleted[name] = (await self.db[name].delete_many(self._q())).deleted_count
        return deleted


# ---------------- users and login (Phase A) ----------------

class EmailTaken(ValueError):
    """An account with this email already exists."""


async def create_user(email: str, password_hash: str, db: AsyncDatabase | None = None) -> dict[str, Any]:
    """email must already be normalised (lower-case). The unique index makes duplicates impossible,
    even if two sign-ups for the same email arrive at the same time."""
    db = db if db is not None else get_db()
    doc = {"email": email, "password_hash": password_hash, "token_version": 0, "created_at": _now()}
    try:
        result = await db.users.insert_one(doc)
    except DuplicateKeyError:
        raise EmailTaken("An account with this email already exists.") from None
    return {**doc, "_id": result.inserted_id}


async def get_user_by_email(email: str, db: AsyncDatabase | None = None) -> dict[str, Any] | None:
    db = db if db is not None else get_db()
    return await db.users.find_one({"email": email})


async def get_user(user_id: str, db: AsyncDatabase | None = None) -> dict[str, Any] | None:
    db = db if db is not None else get_db()
    oid = _oid(user_id)
    return await db.users.find_one({"_id": oid}) if oid else None


async def set_password_hash(user_id: ObjectId, password_hash: str, db: AsyncDatabase | None = None) -> None:
    """Used to upgrade an old hash after a successful login (argon2 parameters changed)."""
    db = db if db is not None else get_db()
    await db.users.update_one({"_id": user_id}, {"$set": {"password_hash": password_hash}})


async def bump_token_version(user_id: str, db: AsyncDatabase | None = None) -> None:
    """Every session token carries the version it was made with; bumping it logs out all sessions."""
    db = db if db is not None else get_db()
    oid = _oid(user_id)
    if oid:
        await db.users.update_one({"_id": oid}, {"$inc": {"token_version": 1}})


async def record_login_failure(email: str, ip: str, db: AsyncDatabase | None = None) -> None:
    db = db if db is not None else get_db()
    await db.login_failures.insert_one({"email": email, "ip": ip, "at": _now()})


async def count_login_failures(email: str, ip: str, since: datetime,
                               db: AsyncDatabase | None = None) -> int:
    """Counted with a time filter too, because MongoDB's TTL cleanup only runs about once a minute."""
    db = db if db is not None else get_db()
    return await db.login_failures.count_documents({"email": email, "ip": ip, "at": {"$gte": since}})


async def delete_user(user: dict[str, Any], db: AsyncDatabase | None = None) -> None:
    """Last step of "delete my account": the user document and its login-failure records."""
    db = db if db is not None else get_db()
    await db.login_failures.delete_many({"email": user["email"]})
    await db.users.delete_one({"_id": user["_id"]})


async def clear_login_failures(email: str, ip: str, db: AsyncDatabase | None = None) -> None:
    db = db if db is not None else get_db()
    await db.login_failures.delete_many({"email": email, "ip": ip})
