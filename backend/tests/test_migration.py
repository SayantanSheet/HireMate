"""The one-time single-user -> multi-user migration (scripts/migrate_to_multiuser.py)."""
from datetime import datetime, timezone

import pytest
from bson import ObjectId
from pymongo import MongoClient

from scripts.migrate_to_multiuser import MigrationError, migrate
from tests.mongo_util import SKIP_MSG, TIMEOUT_MS, check_test_db_name, mongo_test_uri

DB = check_test_db_name("hiremate_migration_test")


@pytest.fixture
def db():
    uri = mongo_test_uri()
    if not uri:
        pytest.skip(SKIP_MSG)
    client = MongoClient(uri, serverSelectionTimeoutMS=TIMEOUT_MS)
    try:
        client.admin.command("ping")
    except Exception:
        pytest.skip(SKIP_MSG + " (could not connect)")
    client.drop_database(DB)
    yield client[DB]
    client.drop_database(DB)
    client.close()


def old_single_user_data(db):
    """What a pre-Phase-B database looks like."""
    now = datetime.now(timezone.utc)
    db.profiles.insert_one({"_id": "me", "name": "Asha", "skills": ["Python"], "resume_text": "cv", "updated_at": now})
    db.jobs.insert_many([{"title": "A", "created_at": now}, {"title": "B", "created_at": now}])
    db.runs.insert_one({"_id": "thread-1", "job_id": "x", "events": []})
    db.applications.insert_one({"thread_id": "thread-1", "status": "applied"})
    db.applications.create_index("status")          # an old single-user index
    me = db.users.insert_one({"email": "asha@example.com", "password_hash": "h", "token_version": 0}).inserted_id
    return me


def test_dry_run_changes_nothing(db):
    old_single_user_data(db)
    report = migrate(db, "asha@example.com")
    assert report["profile"] == "moved to your account"
    assert (report["jobs"], report["runs"], report["applications"]) == (2, 1, 1)
    assert "applications.status_1" in report["obsolete_indexes"]
    assert db.profiles.find_one({"_id": "me"}) is not None
    assert db.jobs.count_documents({"user_id": {"$exists": True}}) == 0
    assert "status_1" in db.applications.index_information()


def test_apply_gives_everything_to_the_account(db):
    uid = old_single_user_data(db)
    migrate(db, "ASHA@example.com", apply=True)
    assert db.profiles.find_one({"_id": "me"}) is None
    profile = db.profiles.find_one({"user_id": uid})
    assert isinstance(profile["_id"], ObjectId) and profile["resume_text"] == "cv"
    for name in ("jobs", "runs", "applications"):
        assert db[name].count_documents({"user_id": {"$ne": uid}}) == 0, name
    assert "status_1" not in db.applications.index_information()
    # running it again finds nothing to do
    again = migrate(db, "asha@example.com", apply=True)
    assert again["profile"] == "nothing to migrate" and again["jobs"] == again["runs"] == again["applications"] == 0


def test_never_takes_other_users_data_or_overwrites_a_profile(db):
    uid = old_single_user_data(db)
    other = ObjectId()
    db.jobs.insert_one({"title": "Bob's", "user_id": other})
    db.profiles.insert_one({"name": "Already mine", "user_id": uid})
    report = migrate(db, "asha@example.com", apply=True)
    assert report["profile"].startswith("skipped")
    assert db.profiles.find_one({"user_id": uid})["name"] == "Already mine"
    assert db.profiles.find_one({"_id": "me"}) is not None             # old one left for you to check
    assert db.jobs.find_one({"title": "Bob's"})["user_id"] == other


def test_unknown_account_is_an_error(db):
    old_single_user_data(db)
    with pytest.raises(MigrationError, match="Sign up"):
        migrate(db, "nobody@example.com")
