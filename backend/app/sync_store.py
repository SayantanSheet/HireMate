"""Synchronous MongoDB access for the agent graph.

Why a second (sync) client? LangGraph's MongoDBSaver is synchronous, and our graph runs
in a worker thread. The FastAPI side keeps using the async client (app/db.py).
"""
from __future__ import annotations

from functools import lru_cache

from bson import ObjectId
from langgraph.checkpoint.mongodb import MongoDBSaver
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.config import get_settings
from app.db import DatabaseUnavailable


@lru_cache
def sync_client() -> MongoClient:
    client = MongoClient(get_settings().mongodb_uri, serverSelectionTimeoutMS=10000, tz_aware=True)
    try:
        client.admin.command("ping")
    except PyMongoError as e:
        raise DatabaseUnavailable("Cannot reach MongoDB Atlas. Check MONGODB_URI in backend/.env and Atlas Network Access.") from e
    return client


def sync_db() -> Database:
    return sync_client()[get_settings().mongodb_db]


def make_checkpointer(db: Database | None = None) -> MongoDBSaver:
    """Graph checkpoints go to <db>.checkpoints and <db>.checkpoint_writes."""
    db = db if db is not None else sync_db()
    return MongoDBSaver(db.client, db_name=db.name)


class MongoStore:
    """The two writes the graph does: save a match, save an application.

    This is the synchronous half of the repository layer. The graph only runs for a job and a
    thread the API already checked belong to the logged-in user (see app/main.py start_run)."""

    def __init__(self, db: Database | None = None) -> None:
        self.db = db if db is not None else sync_db()

    def save_match(self, job_id: str, match: dict) -> None:
        from datetime import datetime, timezone
        self.db.jobs.update_one({"_id": ObjectId(job_id)},
                                {"$set": {"match": match, "match_score": match["score"],
                                          "matched_at": datetime.now(timezone.utc)}})

    def save_application(self, app: dict) -> str:
        """The owner comes from the server-side run record (created by the API for the logged-in
        user), never from graph state, so an application can only land in its run's account."""
        run = self.db.runs.find_one({"_id": app["thread_id"]}, {"user_id": 1})
        if not run or not run.get("user_id"):
            raise RuntimeError("Cannot save the application: this run has no owner.")
        owner = run["user_id"]
        # upsert by (owner, thread_id): if the tracker node runs twice, we still get ONE application
        res = self.db.applications.find_one_and_update(
            {"thread_id": app["thread_id"], "user_id": owner},
            {"$setOnInsert": {**app, "user_id": owner}},
            upsert=True, return_document=True,
        )
        return str(res["_id"])
