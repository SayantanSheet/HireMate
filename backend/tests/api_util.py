"""Helpers for API tests: a fixed test login secret and an httpx client that behaves like the frontend."""
from contextlib import asynccontextmanager

import httpx

from app.config import AuthSettings

TEST_AUTH = AuthSettings(jwt_secret="test-secret-for-hiremate-tests-only-0123456789")
PASSWORD = "correct horse battery"


@asynccontextmanager
async def api_client(app, csrf: bool = True):
    """Like the browser: keeps cookies between requests and (by default) sends the CSRF header."""
    headers = {"X-HireMate-CSRF": "1"} if csrf else {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                 headers=headers) as c:
        yield c


async def signup(c: httpx.AsyncClient, email: str = "asha@example.com", password: str = PASSWORD) -> dict:
    r = await c.post("/api/auth/signup", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    return r.json()
