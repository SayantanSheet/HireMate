"""Login for HireMate: email + password, owned by this backend.

How a session works:
  1. sign up / log in  -> we check the password (argon2id hash) and set a cookie `hm_session`.
  2. the cookie holds a signed JWT: {sub: user id, tv: token version, iat, exp}.
     It is httpOnly (JavaScript cannot read it) and SameSite=Lax (other sites' forms/fetches
     don't carry it), Secure in production. Nothing is kept in localStorage.
  3. every protected request -> `current_user` checks the signature, the expiry, that the user
     still exists, and that `tv` equals the user's current token_version.
  4. log out -> token_version + 1, so the old token stops working even if someone copied it.

Passwords are never stored, logged or returned. Only the argon2 hash is stored.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field

from app import repository
from app.config import AuthSettings
from app.db import LOGIN_FAILURE_WINDOW_S
from app.logging_setup import get_logger

log = get_logger(__name__)

COOKIE_NAME = "hm_session"
JWT_ALGORITHM = "HS256"
MAX_LOGIN_FAILURES = 5          # per (email, IP) within LOGIN_FAILURE_WINDOW_S
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128          # argon2 is deliberately slow; don't let anyone hash megabytes

_hasher = PasswordHasher()      # argon2id with the library's current recommended parameters
# Checked when the email is unknown, so "no such user" takes as long as "wrong password"
# and response time does not reveal which emails have accounts.
_DUMMY_HASH = _hasher.hash("hiremate-dummy-password")


# ---------------- passwords ----------------

def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


# argon2 is deliberately slow (tens of ms of CPU). Run it in a worker thread so one login
# doesn't block every other request on the event loop.
async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password_hash: str, password: str) -> bool:
    return await asyncio.to_thread(verify_password, password_hash, password)


# ---------------- tokens ----------------

def make_token(user: dict[str, Any], settings: AuthSettings, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    claims = {
        "sub": str(user["_id"]),
        "tv": int(user.get("token_version", 0)),
        "iat": now,
        "exp": now + timedelta(minutes=settings.expire_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def read_token(token: str, settings: AuthSettings) -> dict[str, Any] | None:
    """Claims if the token is genuine and not expired; otherwise None (never raises)."""
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALGORITHM],
                            options={"require": ["sub", "tv", "exp", "iat"]})
    except jwt.InvalidTokenError:   # bad signature, expired, malformed, wrong algorithm...
        return None
    if not isinstance(claims.get("sub"), str) or not isinstance(claims.get("tv"), int):
        return None
    return claims


def _settings(request: Request) -> AuthSettings:
    return request.app.state.auth_settings


def _set_session_cookie(response: Response, token: str, settings: AuthSettings) -> None:
    response.set_cookie(
        COOKIE_NAME, token,
        max_age=settings.expire_minutes * 60,
        httponly=True, samesite="lax", secure=settings.cookie_secure, path="/",
    )


def clear_session_cookie(response: Response, settings: AuthSettings) -> None:
    response.delete_cookie(COOKIE_NAME, httponly=True, samesite="lax",
                           secure=settings.cookie_secure, path="/")


# ---------------- the dependency every protected endpoint uses ----------------

NOT_LOGGED_IN = HTTPException(status.HTTP_401_UNAUTHORIZED, "Please log in.")


async def current_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(COOKIE_NAME)
    claims = read_token(token, _settings(request)) if token else None
    if not claims:
        raise NOT_LOGGED_IN
    user = await repository.get_user(claims["sub"])
    if not user or user.get("token_version", 0) != claims["tv"]:   # deleted, or logged out since
        raise NOT_LOGGED_IN
    return user


async def user_data(user: dict = Depends(current_user)) -> repository.UserData:
    """The ONLY way endpoints reach profiles/jobs/runs/applications: already scoped to this user."""
    return repository.UserData(user["_id"])


# ---------------- API ----------------

class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LEN, max_length=MAX_PASSWORD_LEN)


class LoginIn(BaseModel):
    """Login does not repeat the sign-up rules: a wrong-looking password is just a wrong password."""
    email: EmailStr
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LEN)


class PasswordConfirm(BaseModel):
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LEN)


class UserOut(BaseModel):
    id: str
    email: str
    created_at: datetime


def user_out(user: dict[str, Any]) -> dict[str, Any]:
    return {"id": str(user["_id"]), "email": user["email"], "created_at": user["created_at"]}


def _normalise(email: str) -> str:
    return email.strip().lower()


def _client_ip(request: Request) -> str:
    # The direct peer. Behind a reverse proxy you would read a trusted X-Forwarded-For instead.
    return request.client.host if request.client else "unknown"


router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/signup", response_model=UserOut, status_code=201)
async def signup(body: Credentials, request: Request, response: Response):
    try:
        user = await repository.create_user(_normalise(body.email), await hash_password_async(body.password))
    except repository.EmailTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    settings = _settings(request)
    _set_session_cookie(response, make_token(user, settings), settings)
    log.info("New account created")   # no email in logs
    return user_out(user)


@router.post("/login", response_model=UserOut)
async def login(body: LoginIn, request: Request, response: Response):
    email, ip = _normalise(body.email), _client_ip(request)
    since = datetime.now(timezone.utc) - timedelta(seconds=LOGIN_FAILURE_WINDOW_S)
    if await repository.count_login_failures(email, ip, since) >= MAX_LOGIN_FAILURES:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Too many failed attempts. Please wait 15 minutes and try again.",
                            headers={"Retry-After": str(LOGIN_FAILURE_WINDOW_S)})

    user = await repository.get_user_by_email(email)
    ok = await verify_password_async(user["password_hash"] if user else _DUMMY_HASH, body.password)
    if not user or not ok:
        await repository.record_login_failure(email, ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password.")

    await repository.clear_login_failures(email, ip)
    if needs_rehash(user["password_hash"]):
        await repository.set_password_hash(user["_id"], await hash_password_async(body.password))
    settings = _settings(request)
    _set_session_cookie(response, make_token(user, settings), settings)
    return user_out(user)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response):
    """Always succeeds. If the cookie is still valid, every token of this user is revoked."""
    settings = _settings(request)
    token = request.cookies.get(COOKIE_NAME)
    claims = read_token(token, settings) if token else None
    if claims:
        user = await repository.get_user(claims["sub"])
        if user and user.get("token_version", 0) == claims["tv"]:
            await repository.bump_token_version(claims["sub"])
    clear_session_cookie(response, settings)
    response.status_code = 204
    return None


@router.get("/me", response_model=UserOut)
async def me(user: dict = Depends(current_user)):
    return user_out(user)
