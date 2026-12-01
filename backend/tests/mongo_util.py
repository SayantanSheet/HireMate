"""Where DB-backed tests connect.

URI: TEST_MONGODB_URI if set, else MONGODB_URI from backend/.env (your Atlas cluster).
Tests only ever use their own throwaway databases (dropped after each test), never
the app's real database (MONGODB_DB, default 'hiremate').
"""
import os

from dotenv import dotenv_values

from app.config import ENV_FILE

TIMEOUT_MS = 10000  # Atlas is over the internet: allow more than a local server would need


def mongo_test_uri() -> str | None:
    env_file = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    return os.getenv("TEST_MONGODB_URI") or env_file.get("MONGODB_URI") or os.getenv("MONGODB_URI")


def check_test_db_name(name: str) -> str:
    env_file = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    real = os.getenv("MONGODB_DB") or env_file.get("MONGODB_DB") or "hiremate"
    if name == real:
        raise RuntimeError(f"Refusing to run tests against the real database '{real}'.")
    return name


SKIP_MSG = "No MongoDB for tests: set MONGODB_URI in backend/.env (or TEST_MONGODB_URI)"
