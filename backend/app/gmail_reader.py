"""Read-only Gmail client: search messages, read one message. Nothing else.

READ-ONLY by construction:
  - the token only has the gmail.readonly scope (checked in app/gmail_oauth.py), so Google
    itself refuses any send/delete/label/modify call;
  - and this class can't even try: every Gmail call goes through `_get`, which only does HTTP
    GET to gmail.googleapis.com. There is no POST/PUT/PATCH/DELETE code here.
"""
from __future__ import annotations

import base64
import html
import re
from datetime import datetime, timezone
from email.utils import parseaddr
from typing import Any, Protocol

import httpx

from app.agents.email_classifier import MAX_BODY_CHARS, EmailMessage
from app.config import GmailSettings
from app.gmail_oauth import TOKEN_ENDPOINT, GoogleOAuthError

GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
TIMEOUT_S = 15


class GmailAccessExpired(RuntimeError):
    """Google no longer accepts the refresh token (Testing mode: 7 days; or revoked by you)."""


class GmailReader(Protocol):
    async def search(self, query: str, max_results: int) -> list[str]: ...
    async def get(self, gmail_id: str) -> EmailMessage: ...


class HttpGmailReader:
    def __init__(self, settings: GmailSettings, refresh_token: str,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.s = settings
        self._refresh_token = refresh_token
        self._access_token: str | None = None   # memory only, for this one check
        self.transport = transport

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=TIMEOUT_S, transport=self.transport)

    async def _token(self) -> str:
        if self._access_token:
            return self._access_token
        data = {"client_id": self.s.client_id, "client_secret": self.s.client_secret,
                "refresh_token": self._refresh_token, "grant_type": "refresh_token"}
        try:
            async with self._http() as c:
                r = await c.post(TOKEN_ENDPOINT, data=data)   # Google's OAuth server, not Gmail
        except httpx.HTTPError as e:
            raise GoogleOAuthError(f"Could not reach Google ({type(e).__name__}).") from None
        if r.status_code in (400, 401):
            raise GmailAccessExpired("Gmail access has expired or was removed. Reconnect Gmail in Settings.")
        if r.status_code != 200:
            raise GoogleOAuthError(f"Google token refresh failed ({r.status_code}).")
        self._access_token = r.json()["access_token"]
        return self._access_token

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        """The ONLY way this class talks to Gmail: an HTTP GET."""
        token = await self._token()
        try:
            async with self._http() as c:
                r = await c.get(f"{GMAIL_API}/{path}", params=params, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as e:
            raise GoogleOAuthError(f"Could not reach Gmail ({type(e).__name__}).") from None
        if r.status_code == 401:
            raise GmailAccessExpired("Gmail access has expired or was removed. Reconnect Gmail in Settings.")
        if r.status_code != 200:
            raise GoogleOAuthError(f"Gmail returned an error ({r.status_code}).")
        return r.json()

    async def search(self, query: str, max_results: int) -> list[str]:
        data = await self._get("messages", {"q": query, "maxResults": max_results})
        return [m["id"] for m in data.get("messages", [])]

    async def get(self, gmail_id: str) -> EmailMessage:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", gmail_id):   # ids go into a URL path
            raise GoogleOAuthError("Unexpected Gmail message id.")
        return parse_message(await self._get(f"messages/{gmail_id}", {"format": "full"}))


# ---------------- turning Gmail's JSON into an EmailMessage ----------------

def _b64(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _html_to_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", s)
    return html.unescape(re.sub(r"<[^>]+>", " ", s))


def _find_body(part: dict[str, Any], mime: str) -> str | None:
    if part.get("mimeType") == mime and part.get("body", {}).get("data"):
        return _b64(part["body"]["data"])
    for sub in part.get("parts", []) or []:
        found = _find_body(sub, mime)
        if found:
            return found
    return None


def parse_message(msg: dict[str, Any]) -> EmailMessage:
    payload = msg.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    name, address = parseaddr(headers.get("from", ""))
    body = _find_body(payload, "text/plain")
    if body is None:
        html_body = _find_body(payload, "text/html")
        body = _html_to_text(html_body) if html_body else ""
    body = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", body)).strip()
    return EmailMessage(
        gmail_id=msg["id"],
        date=datetime.fromtimestamp(int(msg.get("internalDate", "0")) / 1000, tz=timezone.utc),
        sender_address=address.lower(),
        sender_name=name,
        subject=headers.get("subject", "")[:300],
        snippet=html.unescape(msg.get("snippet", "")),
        body_text=body[:MAX_BODY_CHARS],       # the rest of the email is never kept
    )
