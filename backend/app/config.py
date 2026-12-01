"""Load settings from backend/.env.

Secrets live ONLY in .env (git-ignored), never in code.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# backend/.env, regardless of the folder you run the command from
BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"

DEFAULT_MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b")


class ConfigError(RuntimeError):
    """Raised when a required setting is missing."""


@dataclass(frozen=True)
class Settings:
    # repr=False hides secrets if someone does print(settings)
    groq_api_key: str = field(repr=False)
    mongodb_uri: str = field(repr=False)
    mongodb_db: str = "hiremate"
    groq_models: tuple[str, ...] = DEFAULT_MODELS


def _require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(
            f"{name} is missing. Copy backend/.env.example to backend/.env and set {name}."
        )
    return value


_LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]")


def _require_remote_mongo_uri(uri: str) -> str:
    """App data must live in MongoDB Atlas, never on this machine's disk."""
    hosts = uri.split("://", 1)[-1].split("/", 1)[0].rsplit("@", 1)[-1]
    if any(h.strip().split(":")[0].lower() in _LOCAL_HOSTS or h.strip().startswith("[::1]")
           for h in hosts.split(",")):
        raise ConfigError(
            "MONGODB_URI points to a local MongoDB. Set it to your MongoDB Atlas "
            "connection string (mongodb+srv://...) in backend/.env."
        )
    if "<" in uri or ">" in uri:
        raise ConfigError(
            "MONGODB_URI still contains placeholders like <username>/<password>. "
            "Fill them in backend/.env."
        )
    return uri


@lru_cache  # read .env once, reuse everywhere
def get_settings() -> Settings:
    load_dotenv(ENV_FILE)
    models_raw = os.getenv("GROQ_MODELS", "")
    models = tuple(m.strip() for m in models_raw.split(",") if m.strip()) or DEFAULT_MODELS
    return Settings(
        groq_api_key=_require("GROQ_API_KEY"),
        mongodb_uri=_require_remote_mongo_uri(_require("MONGODB_URI")),
        mongodb_db=os.getenv("MONGODB_DB", "hiremate").strip() or "hiremate",
        groq_models=models,
    )
