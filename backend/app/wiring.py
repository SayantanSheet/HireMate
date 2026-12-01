"""Builds the REAL runner (Groq + fastembed + MongoDB checkpointer). Used by CLI and API."""
from __future__ import annotations

from functools import lru_cache

from bson import ObjectId
from bson.errors import InvalidId

from app.graph import Deps, build_graph
from app.repository import to_api
from app.runner import AgentRunner
from app.sync_store import MongoStore, make_checkpointer, sync_db


@lru_cache
def real_runner() -> AgentRunner:
    store = MongoStore()
    deps = Deps(save_application=store.save_application, save_match=store.save_match)
    return AgentRunner(build_graph(deps, checkpointer=make_checkpointer()))


def load_inputs(user_id: ObjectId, job_id: str) -> tuple[dict | None, dict | None]:
    """The user's profile (with raw text, for the Matcher/Reviewer code checks) and their job."""
    db = sync_db()
    try:
        job = db.jobs.find_one({"_id": ObjectId(job_id), "user_id": user_id})
    except (InvalidId, TypeError):
        job = None
    return to_api(db.profiles.find_one({"user_id": user_id})), to_api(job)
