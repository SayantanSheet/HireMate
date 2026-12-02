"""MongoDB connection using PyMongo's official async client.

(Motor, the old async driver, is deprecated; PyMongo >= 4.13 ships AsyncMongoClient.)
Pattern: connect ONCE at startup, reuse the client, close at shutdown.
In Phase 4 FastAPI's lifespan will call connect()/close().
"""
from __future__ import annotations

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.logging_setup import get_logger

log = get_logger(__name__)

LOGIN_FAILURE_WINDOW_S = 15 * 60   # failed logins are counted over the last 15 minutes
OAUTH_STATE_TTL_S = 10 * 60        # a "Connect Gmail" attempt must finish within 10 minutes

_client: AsyncMongoClient | None = None
_db: AsyncDatabase | None = None


class DatabaseUnavailable(RuntimeError):
    """MongoDB could not be reached. Message never contains the URI (it may hold a password)."""


async def connect(uri: str | None = None, db_name: str | None = None) -> AsyncDatabase:
    global _client, _db
    if _db is not None:
        return _db
    if uri is None or db_name is None:
        from app.config import get_settings

        s = get_settings()
        uri, db_name = uri or s.mongodb_uri, db_name or s.mongodb_db

    client: AsyncMongoClient = AsyncMongoClient(uri, serverSelectionTimeoutMS=10000, tz_aware=True)
    try:
        await client.admin.command("ping")  # fail fast with a clear message
    except PyMongoError as e:
        await client.close()
        raise DatabaseUnavailable(
            "Cannot reach MongoDB Atlas. Check MONGODB_URI (username/password) in "
            "backend/.env and that your IP is in Atlas > Network Access."
        ) from e
    _client, _db = client, client[db_name]
    log.info("Connected to MongoDB database '%s'", db_name)
    return _db


def get_db() -> AsyncDatabase:
    if _db is None:
        raise DatabaseUnavailable("Database not connected. Call `await connect()` first.")
    return _db


async def close() -> None:
    global _client, _db
    if _client is not None:
        await _client.close()
    _client, _db = None, None


# Single-user indexes from before Phase B. scripts/migrate_to_multiuser.py drops them.
OBSOLETE_INDEXES = {
    "profiles": ["updated_at_-1"],
    "jobs": ["created_at_-1"],
    "runs": ["job_id_1"],
    "applications": ["status_1", "job_id_1"],
}


async def ensure_indexes(db: AsyncDatabase | None = None) -> None:
    """Indexes make common queries fast. create_index is idempotent (safe to run every time)."""
    db = db if db is not None else get_db()
    # Multi-user: every data query starts with user_id, so every index starts with user_id too.
    # one profile per user (partial: old single-user docs without user_id don't count)
    await db.profiles.create_index([("user_id", ASCENDING)], unique=True,
                                   partialFilterExpression={"user_id": {"$exists": True}})
    await db.jobs.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    await db.runs.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    await db.runs.create_index([("user_id", ASCENDING), ("job_id", ASCENDING)])
    await db.applications.create_index([("user_id", ASCENDING), ("updated_at", DESCENDING)])
    await db.applications.create_index([("user_id", ASCENDING), ("status", ASCENDING)])
    await db.applications.create_index([("user_id", ASCENDING), ("job_id", ASCENDING)])
    await db.applications.create_index([("thread_id", ASCENDING)])   # tracker upsert (one app per run)
    # Gmail: one connection per user; unfinished "Connect Gmail" attempts expire by themselves
    await db.gmail_connections.create_index([("user_id", ASCENDING)], unique=True)
    await db.oauth_states.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    await db.oauth_states.create_index([("created_at", ASCENDING)], expireAfterSeconds=OAUTH_STATE_TTL_S)
    # Gmail suggestions: one suggestion per email; "already processed" is a per-user Gmail id lookup
    await db.suggestions.create_index([("user_id", ASCENDING), ("gmail_id", ASCENDING)], unique=True)
    await db.suggestions.create_index([("user_id", ASCENDING), ("state", ASCENDING), ("email.date", DESCENDING)])
    await db.processed_emails.create_index([("user_id", ASCENDING), ("gmail_id", ASCENDING)], unique=True)
    # auth: one account per email; failed logins disappear by themselves after the window
    await db.users.create_index([("email", ASCENDING)], unique=True)
    await db.login_failures.create_index([("email", ASCENDING), ("ip", ASCENDING), ("at", DESCENDING)])
    await db.login_failures.create_index([("at", ASCENDING)], expireAfterSeconds=LOGIN_FAILURE_WINDOW_S)
