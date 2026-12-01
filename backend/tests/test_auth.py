"""Login tests: real FastAPI app + throwaway MongoDB database. No AI involved."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from bson import ObjectId
from pymongo import MongoClient

from app import auth
from app.config import AuthSettings, ConfigError, get_auth_settings
from app.main import Services, create_app
from tests.api_util import PASSWORD, TEST_AUTH, api_client, signup
from tests.mongo_util import SKIP_MSG, TIMEOUT_MS, check_test_db_name, mongo_test_uri

URI = mongo_test_uri()
DB = check_test_db_name("hiremate_auth_test")


@pytest.fixture
async def app():
    if not URI:
        pytest.skip(SKIP_MSG)
    sync = MongoClient(URI, serverSelectionTimeoutMS=TIMEOUT_MS)
    try:
        sync.admin.command("ping")
    except Exception:
        pytest.skip(SKIP_MSG + " (could not connect)")
    sync.drop_database(DB)
    application = create_app(Services(), URI, DB, auth_settings=TEST_AUTH, gmail_settings=None)
    application.state.test_db = sync[DB]
    async with application.router.lifespan_context(application):
        yield application
    sync.drop_database(DB)
    sync.close()


@pytest.fixture
async def c(app):
    async with api_client(app) as client:
        yield client


# ---------------- sign up ----------------

async def test_signup_logs_you_in_and_me_works(c):
    user = await signup(c, "Asha@Example.com")
    assert user["email"] == "asha@example.com"               # stored lower-case
    assert "password" not in user and "password_hash" not in user
    cookie = c.cookies.get(auth.COOKIE_NAME)
    assert cookie
    me = await c.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["id"] == user["id"]


async def test_session_cookie_flags(app):
    async with api_client(app) as c:
        r = await c.post("/api/auth/signup", json={"email": "a@example.com", "password": PASSWORD})
    set_cookie = r.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=lax" in set_cookie and "max-age=86400" in set_cookie
    assert "secure" not in set_cookie                          # dev; production sets Secure


async def test_password_is_hashed_with_argon2id(app, c):
    await signup(c)
    stored = app.state.test_db.users.find_one({"email": "asha@example.com"})
    assert stored["password_hash"].startswith("$argon2id$")
    assert PASSWORD not in stored["password_hash"]


async def test_duplicate_email_is_rejected(c):
    await signup(c)
    r = await c.post("/api/auth/signup", json={"email": "ASHA@example.com", "password": PASSWORD})
    assert r.status_code == 409


@pytest.mark.parametrize("body", [
    {"email": "asha@example.com", "password": "short"},       # < 8 characters
    {"email": "not-an-email", "password": PASSWORD},
    {"email": "asha@example.com", "password": "x" * 129},      # too long to hash
])
async def test_signup_validation(c, body):
    assert (await c.post("/api/auth/signup", json=body)).status_code == 422


# ---------------- log in ----------------

async def test_login_success_and_wrong_password(app, c):
    await signup(c)
    async with api_client(app) as other:
        wrong = await other.post("/api/auth/login", json={"email": "asha@example.com", "password": "wrong-password"})
        unknown = await other.post("/api/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json() == unknown.json() == {"detail": "Wrong email or password."}   # no hint which one
        assert auth.COOKIE_NAME not in other.cookies

        ok = await other.post("/api/auth/login", json={"email": "Asha@example.com", "password": PASSWORD})
        assert ok.status_code == 200 and ok.json()["email"] == "asha@example.com"
        assert (await other.get("/api/auth/me")).status_code == 200


async def test_failed_logins_are_rate_limited(app, c):
    await signup(c)
    async with api_client(app) as other:
        bad = {"email": "asha@example.com", "password": "wrong-password"}
        for _ in range(auth.MAX_LOGIN_FAILURES):
            assert (await other.post("/api/auth/login", json=bad)).status_code == 401
        r = await other.post("/api/auth/login", json=bad)
        assert r.status_code == 429 and r.headers["retry-after"] == "900"
        # even the right password is refused while locked
        good = {"email": "asha@example.com", "password": PASSWORD}
        assert (await other.post("/api/auth/login", json=good)).status_code == 429


async def test_successful_login_clears_failures(app, c):
    await signup(c)
    async with api_client(app) as other:
        bad = {"email": "asha@example.com", "password": "wrong-password"}
        good = {"email": "asha@example.com", "password": PASSWORD}
        for _ in range(auth.MAX_LOGIN_FAILURES - 1):
            await other.post("/api/auth/login", json=bad)
        assert (await other.post("/api/auth/login", json=good)).status_code == 200
        for _ in range(auth.MAX_LOGIN_FAILURES - 1):
            await other.post("/api/auth/login", json=bad)
        assert (await other.post("/api/auth/login", json=good)).status_code == 200


# ---------------- log out and tokens ----------------

async def test_logout_revokes_the_token(app, c):
    await signup(c)
    stolen = c.cookies.get(auth.COOKIE_NAME)
    r = await c.post("/api/auth/logout")
    assert r.status_code == 204
    assert (await c.get("/api/auth/me")).status_code == 401          # cookie removed
    async with api_client(app) as attacker:                           # a copy of the old cookie
        attacker.cookies.set(auth.COOKIE_NAME, stolen)
        assert (await attacker.get("/api/auth/me")).status_code == 401
    assert (await c.post("/api/auth/logout")).status_code == 204     # logging out twice is fine


async def test_expired_token_is_rejected(app, c):
    user = await signup(c)
    past = datetime.now(timezone.utc) - timedelta(minutes=TEST_AUTH.expire_minutes + 1)
    token = auth.make_token({"_id": ObjectId(user["id"]), "token_version": 0}, TEST_AUTH, now=past)
    async with api_client(app) as other:
        other.cookies.set(auth.COOKIE_NAME, token)
        assert (await other.get("/api/auth/me")).status_code == 401


async def test_forged_tokens_are_rejected(app, c):
    user = await signup(c)
    good_claims = {"sub": user["id"], "tv": 0, "iat": datetime.now(timezone.utc),
                   "exp": datetime.now(timezone.utc) + timedelta(hours=1)}
    forged = [
        jwt.encode(good_claims, "a-different-secret-that-is-long-enough-123", algorithm="HS256"),
        jwt.encode(good_claims, None, algorithm="none"),                       # unsigned
        c.cookies.get(auth.COOKIE_NAME)[:-2] + "xx",                            # tampered signature
        jwt.encode({**good_claims, "sub": str(ObjectId())}, TEST_AUTH.jwt_secret, algorithm="HS256"),  # no such user
        "not-a-jwt",
    ]
    for token in forged:
        async with api_client(app) as other:
            other.cookies.set(auth.COOKIE_NAME, token)
            assert (await other.get("/api/auth/me")).status_code == 401, token


# ---------------- protection of the rest of the API ----------------

@pytest.mark.parametrize("method,path", [
    ("GET", "/api/resume"), ("GET", "/api/jobs"), ("GET", "/api/jobs/x"), ("POST", "/api/jobs"),
    ("POST", "/api/jobs/x/match"), ("POST", "/api/jobs/x/run"), ("GET", "/api/runs/x"),
    ("GET", "/api/runs/x/stream"), ("POST", "/api/runs/x/decision"), ("POST", "/api/runs/x/retry"),
    ("GET", "/api/applications"), ("PATCH", "/api/applications/x"), ("GET", "/api/stats"),
    ("PUT", "/api/resume"), ("POST", "/api/resume"), ("DELETE", "/api/account"),
])
async def test_data_endpoints_need_login(c, method, path):
    assert (await c.request(method, path, json={})).status_code == 401


async def test_health_is_public(c):
    assert (await c.get("/api/health")).status_code == 200


async def test_state_changing_requests_need_csrf_header(app):
    async with api_client(app, csrf=False) as c:
        r = await c.post("/api/auth/signup", json={"email": "a@example.com", "password": PASSWORD})
        assert r.status_code == 403 and r.json()["detail"] == "Missing CSRF header."
        assert (await c.post("/api/auth/login", json={"email": "a@example.com", "password": PASSWORD})).status_code == 403
        assert (await c.get("/api/health")).status_code == 200               # GET is fine


async def test_cors_allows_frontend_with_credentials_only(c):
    ok = await c.options("/api/auth/login", headers={
        "Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-hiremate-csrf"})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert ok.headers["access-control-allow-credentials"] == "true"
    evil = await c.options("/api/auth/login", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-hiremate-csrf"})
    assert "access-control-allow-origin" not in evil.headers


# ---------------- settings ----------------

def test_auth_settings_need_a_long_secret(monkeypatch):
    with pytest.raises(ConfigError):
        AuthSettings(jwt_secret="too-short")
    monkeypatch.setattr("app.config.load_dotenv", lambda *a, **k: None)   # ignore the real .env
    monkeypatch.delenv("JWT_SECRET", raising=False)
    get_auth_settings.cache_clear()
    try:
        with pytest.raises(ConfigError, match="JWT_SECRET"):
            get_auth_settings()
        monkeypatch.setenv("JWT_SECRET", "s" * 40)
        monkeypatch.setenv("APP_ENV", "production")
        get_auth_settings.cache_clear()
        s = get_auth_settings()
        assert s.cookie_secure and s.expire_minutes == 1440
        assert "s" * 40 not in repr(s)                                   # secret hidden from logs
    finally:
        get_auth_settings.cache_clear()
