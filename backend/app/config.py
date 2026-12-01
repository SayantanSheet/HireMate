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


MIN_JWT_SECRET_LEN = 32


@dataclass(frozen=True)
class AuthSettings:
    """Login settings. Kept apart from Settings so auth (and its tests) never need a Groq key."""
    jwt_secret: str = field(repr=False)
    expire_minutes: int = 1440            # 24 hours
    cookie_secure: bool = False           # True in production: cookie only sent over HTTPS

    def __post_init__(self) -> None:
        if len(self.jwt_secret) < MIN_JWT_SECRET_LEN:
            raise ConfigError(
                f"JWT_SECRET must be at least {MIN_JWT_SECRET_LEN} characters. Generate one with: "
                "python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            )
        if self.expire_minutes <= 0:
            raise ConfigError("JWT_EXPIRE_MINUTES must be a positive number of minutes.")


@lru_cache
def get_auth_settings() -> AuthSettings:
    load_dotenv(ENV_FILE)
    raw_minutes = os.getenv("JWT_EXPIRE_MINUTES", "").strip() or "1440"
    try:
        minutes = int(raw_minutes)
    except ValueError:
        raise ConfigError("JWT_EXPIRE_MINUTES must be a whole number of minutes.") from None
    return AuthSettings(
        jwt_secret=_require("JWT_SECRET"),
        expire_minutes=minutes,
        cookie_secure=os.getenv("APP_ENV", "").strip().lower() == "production",
    )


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
