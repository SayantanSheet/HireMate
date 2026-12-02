"""One-time migration: give the old single-user data to one account.

Before Phase B there was ONE profile (`_id: "me"`) and jobs/runs/applications had no owner.
This script gives all of that ownerless data to the account you name.

  python -m scripts.migrate_to_multiuser --email you@example.com          # dry run: only reports
  python -m scripts.migrate_to_multiuser --email you@example.com --apply  # really changes data

Sign up in the web app first (the account must exist). Safe to run twice: the second run finds
nothing left to migrate. It never touches data that already has an owner.
"""
from __future__ import annotations

import argparse
import sys
from typing import Any

from pymongo.database import Database

from app.db import OBSOLETE_INDEXES

LEGACY_PROFILE_ID = "me"
OWNED_COLLECTIONS = ("jobs", "runs", "applications")
NO_OWNER = {"user_id": {"$exists": False}}


class MigrationError(RuntimeError):
    pass


def migrate(db: Database, email: str, apply: bool = False) -> dict[str, Any]:
    """Returns a report of what was (or, in a dry run, would be) changed."""
    user = db.users.find_one({"email": email.strip().lower()})
    if not user:
        raise MigrationError(f"No account for {email}. Sign up in the web app first, then run this again.")
    uid = user["_id"]
    report: dict[str, Any] = {"user": user["email"], "applied": apply}

    # profile: the old fixed _id "me" -> a normal document owned by the user
    legacy = db.profiles.find_one({"_id": LEGACY_PROFILE_ID, **NO_OWNER})
    if legacy is None:
        report["profile"] = "nothing to migrate"
    elif db.profiles.find_one({"user_id": uid}):
        report["profile"] = "skipped: this account already has a profile (old one left untouched)"
    else:
        report["profile"] = "moved to your account"
        if apply:
            new_doc = {k: v for k, v in legacy.items() if k != "_id"}
            db.profiles.insert_one({**new_doc, "user_id": uid})   # new ObjectId _id
            db.profiles.delete_one({"_id": LEGACY_PROFILE_ID})

    for name in OWNED_COLLECTIONS:
        report[name] = db[name].count_documents(NO_OWNER)
        if apply and report[name]:
            db[name].update_many(NO_OWNER, {"$set": {"user_id": uid}})

    # old single-field indexes (e.g. applications.status_1) are useless now that every query
    # starts with user_id; the app creates the new compound indexes at startup
    dropped = []
    for name, index_names in OBSOLETE_INDEXES.items():
        existing = db[name].index_information() if name in db.list_collection_names() else {}
        for idx in index_names:
            if idx in existing:
                dropped.append(f"{name}.{idx}")
                if apply:
                    db[name].drop_index(idx)
    report["obsolete_indexes"] = dropped
    return report


def _print(report: dict[str, Any]) -> None:
    verb = "Migrated" if report["applied"] else "DRY RUN - would migrate"
    print(f"{verb} for account {report['user']}:")
    print(f"  profile:       {report['profile']}")
    for name in OWNED_COLLECTIONS:
        print(f"  {name + ':':<14} {report[name]} document(s) without an owner")
    print(f"  old indexes:   {', '.join(report['obsolete_indexes']) or 'none'}")
    if not report["applied"]:
        print("\nNothing was changed. Run again with --apply to do it.")


def main() -> int:
    ap = argparse.ArgumentParser(prog="migrate_to_multiuser")
    ap.add_argument("--email", required=True, help="the account that gets the old data")
    ap.add_argument("--apply", action="store_true", help="really change data (default: dry run)")
    args = ap.parse_args()
    from app.config import ConfigError
    from app.db import DatabaseUnavailable
    from app.sync_store import sync_db
    try:
        _print(migrate(sync_db(), args.email, apply=args.apply))
        return 0
    except (MigrationError, ConfigError, DatabaseUnavailable) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
