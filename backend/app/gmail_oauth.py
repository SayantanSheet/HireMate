"""Connect Gmail (READ-ONLY) with Google OAuth 2.0. Separate from HireMate login.

Flow ("authorization code" + PKCE, backend callback):
  1. POST /api/gmail/connect   -> we make a random `state` + PKCE verifier, store them for YOU
                                  (10 min, single use) and return Google's consent URL.
  2. the browser goes to Google, you approve "View your email messages and settings".
  3. GET /api/gmail/callback   -> Google sends you back with ?code&state. We check that the state
                                  is yours, unused and recent, exchange the code (with the PKCE
                                  verifier and our client secret), check that Google granted
                                  EXACTLY gmail.readonly, and store the refresh token ENCRYPTED.
  4. POST /api/gmail/disconnect -> revoke the token at Google, delete it here.

Code locks (not just promises):
  - SCOPE is the only scope this module can ask for; a token with any other scope is revoked
    and refused.
  - Tokens are never logged or sent to the browser. Only the Fernet-encrypted refresh token is
    stored; access tokens live in memory for one request.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from app import auth, repository
from app.config import GmailSettings
from app.logging_setup import get_logger

log = get_logger(__name__)

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"   # the ONLY scope, ever
AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
PROFILE_ENDPOINT = "https://gmail.googleapis.com/gmail/v1/users/me/profile"   # read-only; gives the address
TIMEOUT_S = 10


class GoogleOAuthError(RuntimeError):
    """Google refused or could not be reached. Message is safe to show (no tokens in it)."""


class GmailTokenUnreadable(RuntimeError):
    """The stored token can't be decrypted (GMAIL_TOKEN_KEY changed). Reconnect Gmail."""


# ---------------- encryption at rest ----------------

class TokenCipher:
    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode())

    def encrypt(self, token: str) -> str:
        return self._fernet.encrypt(token.encode()).decode()

    def decrypt(self, token_enc: str) -> str:
        try:
            return self._fernet.decrypt(token_enc.encode()).decode()
        except InvalidToken:
            raise GmailTokenUnreadable("Stored Gmail token can't be read. Disconnect and connect Gmail again.") from None


# ---------------- PKCE + state helpers ----------------

def new_pkce_pair() -> tuple[str, str]:
    """(verifier, S256 challenge). Even a stolen `code` is useless without the verifier."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def hash_state(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def granted_exactly_readonly(scope_field: str | None) -> bool:
    return set((scope_field or "").split()) == {SCOPE}


# ---------------- talking to Google ----------------

class GoogleClient(Protocol):
    def auth_url(self, state: str, code_challenge: str) -> str: ...
    async def exchange_code(self, code: str, code_verifier: str) -> dict[str, Any]: ...
    async def gmail_address(self, access_token: str) -> str: ...
    async def revoke(self, token: str) -> bool: ...


class GoogleOAuthClient:
    """The real one (httpx). Tests use a fake with the same four methods."""

    def __init__(self, settings: GmailSettings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.s = settings
        self.transport = transport   # tests pass httpx.MockTransport; None = the real network

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT_S, transport=self.transport)

    def auth_url(self, state: str, code_challenge: str) -> str:
        return AUTH_ENDPOINT + "?" + urlencode({
            "client_id": self.s.client_id,
            "redirect_uri": self.s.redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",        # we need a refresh token for "Check Gmail now" later
            "prompt": "consent",             # always return a refresh token, even on reconnect
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        })

    async def exchange_code(self, code: str, code_verifier: str) -> dict[str, Any]:
        data = {"code": code, "code_verifier": code_verifier, "client_id": self.s.client_id,
                "client_secret": self.s.client_secret, "redirect_uri": self.s.redirect_uri,
                "grant_type": "authorization_code"}
        try:
            async with self._http() as c:
                r = await c.post(TOKEN_ENDPOINT, data=data)
        except httpx.HTTPError as e:
            raise GoogleOAuthError(f"Could not reach Google ({type(e).__name__}).") from None
        if r.status_code != 200:
            # Google's error code only (e.g. invalid_grant), never the request or response body
            code_name = (r.json().get("error") if r.headers.get("content-type", "").startswith("application/json")
                         else None) or r.status_code
            raise GoogleOAuthError(f"Google refused the sign-in ({code_name}).")
        return r.json()

    async def gmail_address(self, access_token: str) -> str:
        try:
            async with self._http() as c:
                r = await c.get(PROFILE_ENDPOINT, headers={"Authorization": f"Bearer {access_token}"})
        except httpx.HTTPError as e:
            raise GoogleOAuthError(f"Could not reach Gmail ({type(e).__name__}).") from None
        if r.status_code != 200:
            raise GoogleOAuthError(f"Gmail did not accept the new token ({r.status_code}).")
        return r.json()["emailAddress"]

    async def revoke(self, token: str) -> bool:
        """True if Google confirms, or says the token is already invalid (e.g. it expired)."""
        try:
            async with self._http() as c:
                r = await c.post(REVOKE_ENDPOINT, data={"token": token})
        except httpx.HTTPError:
            return False
        if r.status_code == 200:
            return True
        try:
            return r.status_code == 400 and r.json().get("error") == "invalid_token"
        except ValueError:
            return False


# ---------------- helpers used by the endpoints (and account deletion) ----------------

def _settings(request: Request) -> GmailSettings | None:
    return request.app.state.gmail_settings


def _client(request: Request) -> GoogleClient:
    return request.app.state.google_client


def _require_configured(request: Request) -> GmailSettings:
    s = _settings(request)
    if s is None:
        raise HTTPException(503, "Gmail is not set up on this server. See docs/GMAIL_SETUP.md.")
    return s


async def revoke_and_forget(request: Request, repo: repository.UserData) -> bool | None:
    """Disconnect: revoke at Google (best effort), then ALWAYS delete our copy.
    Returns None if nothing was connected, else whether Google confirmed the revoke."""
    conn = await repo.get_gmail_connection()
    if not conn:
        return None
    revoked = False
    settings = _settings(request)
    if settings is not None:
        try:
            token = TokenCipher(settings.token_key).decrypt(conn["refresh_token_enc"])
            revoked = await _client(request).revoke(token)
        except GmailTokenUnreadable:
            revoked = False
    await repo.delete_gmail_connection()
    if not revoked:
        log.warning("Gmail token deleted here, but Google did not confirm the revoke")
    return revoked


# ---------------- API ----------------

class GmailStatus(BaseModel):
    configured: bool
    connected: bool
    email: str | None = None
    connected_at: datetime | None = None
    needs_reconnect: bool = False      # Google stopped accepting the token (e.g. Testing mode's 7 days)


class ConnectOut(BaseModel):
    auth_url: str


class DisconnectOut(BaseModel):
    was_connected: bool
    revoked_at_google: bool


router = APIRouter(prefix="/api/gmail", tags=["gmail"])

# The callback result is passed to the Settings page as one of these fixed words only
# (never Google's text), so nothing from the URL is reflected into the page.
RESULTS = ("connected", "denied", "expired", "wrong_scope", "failed", "login")


def _back_to_settings(request: Request, result: str) -> RedirectResponse:
    assert result in RESULTS
    s = _settings(request)
    base = s.frontend_url if s else "http://localhost:3000"
    if result == "login":
        return RedirectResponse(f"{base}/login?next=%2Fsettings", status_code=303)
    return RedirectResponse(f"{base}/settings?gmail={result}", status_code=303)


@router.get("/status", response_model=GmailStatus)
async def status(request: Request, repo: repository.UserData = Depends(auth.user_data)):
    conn = await repo.get_gmail_connection()
    return {"configured": _settings(request) is not None, "connected": conn is not None,
            "email": (conn or {}).get("email"), "connected_at": (conn or {}).get("connected_at"),
            "needs_reconnect": bool((conn or {}).get("needs_reconnect"))}


@router.post("/connect", response_model=ConnectOut)
async def connect(request: Request, repo: repository.UserData = Depends(auth.user_data)):
    _require_configured(request)
    state = secrets.token_urlsafe(32)
    verifier, challenge = new_pkce_pair()
    await repo.save_oauth_state(hash_state(state), verifier)
    return {"auth_url": _client(request).auth_url(state, challenge)}


@router.get("/callback", include_in_schema=False)
async def callback(request: Request, state: str | None = None, code: str | None = None, error: str | None = None):
    """Google redirects the BROWSER here (a top-level GET, so the SameSite=Lax login cookie is
    sent). Every outcome is a redirect back to the Settings page, never a JSON error page."""
    if _settings(request) is None:
        return _back_to_settings(request, "failed")
    try:
        user = await auth.current_user(request)
    except HTTPException:
        return _back_to_settings(request, "login")
    repo = repository.UserData(user["_id"])

    # The state must be one WE issued, to THIS user, recently, and not used before. This is what
    # stops an attacker from tricking you into connecting THEIR mailbox (login CSRF).
    pending = await repo.pop_oauth_state(hash_state(state)) if state else None
    if pending is None:
        return _back_to_settings(request, "expired")
    if error or not code:                       # e.g. error=access_denied: you clicked "Cancel"
        return _back_to_settings(request, "denied")

    settings, google = _settings(request), _client(request)
    try:
        tokens = await google.exchange_code(code, pending["code_verifier"])
    except GoogleOAuthError as e:
        log.warning("Gmail connect failed: %s", e)
        return _back_to_settings(request, "failed")

    refresh, access = tokens.get("refresh_token"), tokens.get("access_token")
    if not granted_exactly_readonly(tokens.get("scope")):
        # you unticked the Gmail box, or somehow more was granted: refuse and give it all back
        for t in (refresh, access):
            if t:
                await google.revoke(t)
        return _back_to_settings(request, "wrong_scope")
    if not refresh or not access:
        return _back_to_settings(request, "failed")

    try:
        email = await google.gmail_address(access)
    except GoogleOAuthError as e:
        log.warning("Gmail connect failed: %s", e)
        await google.revoke(refresh)
        return _back_to_settings(request, "failed")

    await revoke_and_forget(request, repo)      # reconnecting: retire the old token first
    await repo.save_gmail_connection(email, TokenCipher(settings.token_key).encrypt(refresh), SCOPE)
    log.info("Gmail connected (read-only)")
    return _back_to_settings(request, "connected")


@router.post("/disconnect", response_model=DisconnectOut)
async def disconnect(request: Request, repo: repository.UserData = Depends(auth.user_data)):
    revoked = await revoke_and_forget(request, repo)
    return {"was_connected": revoked is not None, "revoked_at_google": bool(revoked)}
