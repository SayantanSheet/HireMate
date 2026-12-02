"""Connect / disconnect Gmail. A FAKE Google client: no network, no real Google account."""
import base64
import hashlib
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from bson import ObjectId
from cryptography.fernet import Fernet
from pymongo import MongoClient

from app import gmail_oauth
from app.config import ConfigError, GmailSettings, get_gmail_settings
from app.gmail_oauth import SCOPE, GoogleOAuthClient, GoogleOAuthError, TokenCipher
from app.main import Services, create_app
from tests.api_util import PASSWORD, TEST_AUTH, api_client, signup
from tests.mongo_util import SKIP_MSG, TIMEOUT_MS, check_test_db_name, mongo_test_uri

URI = mongo_test_uri()
DB = check_test_db_name("hiremate_gmail_test")
GMAIL = GmailSettings(client_id="cid.apps.googleusercontent.com", client_secret="client-secret",
                      token_key=Fernet.generate_key().decode(), frontend_url="http://localhost:3000")
SETTINGS_URL = "http://localhost:3000/settings?gmail="


class FakeGoogle:
    """Same four methods as GoogleOAuthClient. Records what it was asked to do."""

    def __init__(self, settings=None):
        self.real = GoogleOAuthClient(GMAIL)   # build URLs exactly like the real client
        self.scope = SCOPE
        self.refresh = "refresh-token-SECRET"
        self.fail_exchange = False
        self.revoke_ok = True
        self.exchanged, self.revoked, self.urls = [], [], []

    def auth_url(self, state, code_challenge):
        url = self.real.auth_url(state, code_challenge)
        self.urls.append(url)
        return url

    async def exchange_code(self, code, code_verifier):
        if self.fail_exchange:
            raise GoogleOAuthError("Google refused the sign-in (invalid_grant).")
        self.exchanged.append((code, code_verifier))
        return {"access_token": "access-token", "refresh_token": self.refresh, "scope": self.scope,
                "expires_in": 3599, "token_type": "Bearer"}

    async def gmail_address(self, access_token):
        assert access_token == "access-token"
        return "asha.gmail@example.com"

    async def revoke(self, token):
        self.revoked.append(token)
        return self.revoke_ok


@pytest.fixture
def google():
    return FakeGoogle()


@pytest.fixture
async def app(google):
    if not URI:
        pytest.skip(SKIP_MSG)
    sync = MongoClient(URI, serverSelectionTimeoutMS=TIMEOUT_MS)
    try:
        sync.admin.command("ping")
    except Exception:
        pytest.skip(SKIP_MSG + " (could not connect)")
    sync.drop_database(DB)
    application = create_app(Services(google_client_factory=lambda s: google), URI, DB,
                             auth_settings=TEST_AUTH, gmail_settings=GMAIL)
    application.state.test_db = sync[DB]
    async with application.router.lifespan_context(application):
        yield application
    sync.drop_database(DB)
    sync.close()


@pytest.fixture
async def c(app):
    async with api_client(app) as client:
        await signup(client)
        yield client


async def start_connect(c):
    r = await c.post("/api/gmail/connect")
    assert r.status_code == 200
    q = parse_qs(urlparse(r.json()["auth_url"]).query)
    return q["state"][0], q


async def callback(c, **params):
    return await c.get("/api/gmail/callback", params=params)


# ---------------- connect ----------------

async def test_consent_url_asks_only_for_gmail_readonly(app, c):
    state, q = await start_connect(c)
    assert r_url_host(c, app) == "accounts.google.com"
    assert q["scope"] == [SCOPE]                                # exactly one scope, read-only
    assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"]
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == [GMAIL.client_id]
    assert q["redirect_uri"] == [GMAIL.redirect_uri] and len(state) >= 40
    stored = app.state.test_db.oauth_states.find_one({})
    assert stored["_id"] != state and stored["_id"] == hashlib.sha256(state.encode()).hexdigest()   # only a hash


def r_url_host(c, app):
    return urlparse(app.state.google_client.urls[-1]).hostname


async def test_full_connect_stores_only_an_encrypted_token(app, c, google):
    state, q = await start_connect(c)
    r = await callback(c, state=state, code="auth-code")
    assert r.status_code == 303 and r.headers["location"] == SETTINGS_URL + "connected"

    code, verifier = google.exchanged[0]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert code == "auth-code" and q["code_challenge"] == [challenge]   # PKCE verifier matches

    doc = app.state.test_db.gmail_connections.find_one({})
    assert google.refresh not in str(doc)                                # never stored in plain text
    assert TokenCipher(GMAIL.token_key).decrypt(doc["refresh_token_enc"]) == google.refresh
    assert doc["scope"] == SCOPE and "access_token" not in str(doc)

    st = (await c.get("/api/gmail/status")).json()
    assert st["configured"] and st["connected"] and st["email"] == "asha.gmail@example.com"
    assert "token" not in str(st)
    assert app.state.test_db.oauth_states.count_documents({}) == 0      # state used up


# ---------------- the state parameter ----------------

async def test_state_is_single_use(c):
    state, _ = await start_connect(c)
    await callback(c, state=state, code="auth-code")
    r = await callback(c, state=state, code="auth-code")
    assert r.headers["location"] == SETTINGS_URL + "expired"


@pytest.mark.parametrize("params", [{"code": "x"}, {"state": "made-up", "code": "x"}])
async def test_missing_or_unknown_state_is_refused(app, c, google, params):
    await start_connect(c)
    r = await callback(c, **params)
    assert r.headers["location"] == SETTINGS_URL + "expired"
    assert google.exchanged == [] and app.state.test_db.gmail_connections.count_documents({}) == 0


async def test_old_state_is_refused(app, c, google):
    state, _ = await start_connect(c)
    app.state.test_db.oauth_states.update_many({}, {"$set": {"created_at": datetime.now(timezone.utc) - timedelta(minutes=11)}})
    r = await callback(c, state=state, code="x")
    assert r.headers["location"] == SETTINGS_URL + "expired" and google.exchanged == []


async def test_someone_elses_state_cannot_connect_their_mailbox_to_you(app, c, google):
    """Login-CSRF: Bob starts a connect and tricks Asha into opening his callback link."""
    async with api_client(app) as bob:
        await signup(bob, "bob@example.com")
        bob_state, _ = await start_connect(bob)
    r = await callback(c, state=bob_state, code="bobs-code")             # Asha's browser
    assert r.headers["location"] == SETTINGS_URL + "expired"
    assert google.exchanged == [] and app.state.test_db.gmail_connections.count_documents({}) == 0


async def test_callback_without_login_goes_to_login(app, c):
    state, _ = await start_connect(c)
    async with api_client(app) as anon:
        r = await callback(anon, state=state, code="x")
    assert r.status_code == 303 and r.headers["location"] == "http://localhost:3000/login?next=%2Fsettings"


# ---------------- what Google sends back ----------------

async def test_cancel_at_google(app, c, google):
    state, _ = await start_connect(c)
    r = await callback(c, state=state, error="access_denied")
    assert r.headers["location"] == SETTINGS_URL + "denied"
    assert google.exchanged == [] and not (await c.get("/api/gmail/status")).json()["connected"]


@pytest.mark.parametrize("scope", [
    "https://www.googleapis.com/auth/userinfo.email",                                   # Gmail box unticked
    SCOPE + " https://www.googleapis.com/auth/gmail.modify",                             # more than read-only
    SCOPE + " https://mail.google.com/",
])
async def test_anything_but_exactly_readonly_is_revoked_and_refused(app, c, google, scope):
    google.scope = scope
    state, _ = await start_connect(c)
    r = await callback(c, state=state, code="auth-code")
    assert r.headers["location"] == SETTINGS_URL + "wrong_scope"
    assert set(google.revoked) == {google.refresh, "access-token"}      # handed straight back
    assert app.state.test_db.gmail_connections.count_documents({}) == 0


async def test_google_error_during_exchange(app, c, google):
    google.fail_exchange = True
    state, _ = await start_connect(c)
    r = await callback(c, state=state, code="bad")
    assert r.headers["location"] == SETTINGS_URL + "failed"
    assert app.state.test_db.gmail_connections.count_documents({}) == 0


async def test_reconnect_revokes_the_old_token(app, c, google):
    state, _ = await start_connect(c)
    await callback(c, state=state, code="a")
    google.refresh = "second-refresh-token"
    state, _ = await start_connect(c)
    await callback(c, state=state, code="b")
    assert google.revoked == ["refresh-token-SECRET"]
    assert app.state.test_db.gmail_connections.count_documents({}) == 1


# ---------------- disconnect ----------------

async def test_disconnect_revokes_and_deletes(app, c, google):
    state, _ = await start_connect(c)
    await callback(c, state=state, code="a")
    r = await c.post("/api/gmail/disconnect")
    assert r.json() == {"was_connected": True, "revoked_at_google": True}
    assert google.revoked == [google.refresh]
    assert app.state.test_db.gmail_connections.count_documents({}) == 0
    assert (await c.post("/api/gmail/disconnect")).json() == {"was_connected": False, "revoked_at_google": False}


async def test_disconnect_deletes_even_if_google_does_not_answer(app, c, google):
    state, _ = await start_connect(c)
    await callback(c, state=state, code="a")
    google.revoke_ok = False
    r = await c.post("/api/gmail/disconnect")
    assert r.json() == {"was_connected": True, "revoked_at_google": False}
    assert app.state.test_db.gmail_connections.count_documents({}) == 0


async def test_deleting_the_account_revokes_gmail(app, c, google):
    state, _ = await start_connect(c)
    await callback(c, state=state, code="a")
    assert (await c.request("DELETE", "/api/account", json={"password": PASSWORD})).status_code == 204
    assert google.revoked == [google.refresh]
    assert app.state.test_db.gmail_connections.count_documents({}) == 0


# ---------------- isolation and protection ----------------

async def test_other_users_do_not_see_my_connection(app, c):
    state, _ = await start_connect(c)
    await callback(c, state=state, code="a")
    async with api_client(app) as bob:
        await signup(bob, "bob@example.com")
        assert (await bob.get("/api/gmail/status")).json()["connected"] is False
        assert (await bob.post("/api/gmail/disconnect")).json()["was_connected"] is False
    assert (await c.get("/api/gmail/status")).json()["connected"] is True


async def test_gmail_endpoints_need_login_and_csrf(app):
    async with api_client(app) as anon:
        assert (await anon.get("/api/gmail/status")).status_code == 401
        assert (await anon.post("/api/gmail/connect")).status_code == 401
        assert (await anon.post("/api/gmail/disconnect")).status_code == 401
    async with api_client(app, csrf=False) as no_csrf:
        assert (await no_csrf.post("/api/gmail/connect")).status_code == 403


async def test_feature_off_when_not_configured():
    if not URI:
        pytest.skip(SKIP_MSG)
    app = create_app(Services(), URI, DB, auth_settings=TEST_AUTH, gmail_settings=None)
    async with app.router.lifespan_context(app):
        async with api_client(app) as c:
            await signup(c, f"{ObjectId()}@example.com")
            assert (await c.get("/api/gmail/status")).json() == {
                "configured": False, "connected": False, "email": None, "connected_at": None,
                "needs_reconnect": False}
            r = await c.post("/api/gmail/connect")
            assert r.status_code == 503 and "GMAIL_SETUP" in r.json()["detail"]
    MongoClient(URI, serverSelectionTimeoutMS=TIMEOUT_MS).drop_database(DB)


# ---------------- the real Google client, against a mock HTTP transport ----------------

async def test_real_client_sends_the_right_token_request():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["form"] = parse_qs(request.content.decode())
        return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "scope": SCOPE})

    client = GoogleOAuthClient(GMAIL, transport=httpx.MockTransport(handler))
    tokens = await client.exchange_code("the-code", "the-verifier")
    assert tokens["refresh_token"] == "r" and seen["url"] == gmail_oauth.TOKEN_ENDPOINT
    assert seen["form"]["grant_type"] == ["authorization_code"] and seen["form"]["code_verifier"] == ["the-verifier"]
    assert seen["form"]["client_secret"] == ["client-secret"]


async def test_real_client_errors_do_not_leak_details():
    def handler(request):
        return httpx.Response(400, json={"error": "invalid_grant", "error_description": "secret stuff"})
    client = GoogleOAuthClient(GMAIL, transport=httpx.MockTransport(handler))
    with pytest.raises(GoogleOAuthError) as e:
        await client.exchange_code("c", "v")
    assert "invalid_grant" in str(e.value) and "secret stuff" not in str(e.value)


@pytest.mark.parametrize("status,body,expected", [
    (200, {}, True),
    (400, {"error": "invalid_token"}, True),     # already expired/revoked: fine
    (500, {"error": "backend"}, False),
])
async def test_real_client_revoke(status, body, expected):
    client = GoogleOAuthClient(GMAIL, transport=httpx.MockTransport(lambda r: httpx.Response(status, json=body)))
    assert await client.revoke("t") is expected


# ---------------- settings and encryption ----------------

def test_cipher_roundtrip_and_wrong_key():
    enc = TokenCipher(GMAIL.token_key).encrypt("my-refresh-token")
    assert "my-refresh-token" not in enc
    assert TokenCipher(GMAIL.token_key).decrypt(enc) == "my-refresh-token"
    with pytest.raises(gmail_oauth.GmailTokenUnreadable):
        TokenCipher(Fernet.generate_key().decode()).decrypt(enc)


def test_gmail_settings_from_env(monkeypatch):
    monkeypatch.setattr("app.config.load_dotenv", lambda *a, **k: None)
    for name in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GMAIL_TOKEN_KEY", "GOOGLE_REDIRECT_URI", "FRONTEND_URL"):
        monkeypatch.delenv(name, raising=False)
    get_gmail_settings.cache_clear()
    try:
        assert get_gmail_settings() is None                       # not set up: feature off
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
        get_gmail_settings.cache_clear()
        with pytest.raises(ConfigError, match="GOOGLE_CLIENT_SECRET"):
            get_gmail_settings()                                    # half set up: loud error
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "sec")
        monkeypatch.setenv("GMAIL_TOKEN_KEY", "not-a-fernet-key")
        get_gmail_settings.cache_clear()
        with pytest.raises(ConfigError, match="Fernet"):
            get_gmail_settings()
        monkeypatch.setenv("GMAIL_TOKEN_KEY", Fernet.generate_key().decode())
        get_gmail_settings.cache_clear()
        s = get_gmail_settings()
        assert s.redirect_uri == "http://localhost:8000/api/gmail/callback"
        assert "sec" not in repr(s) and s.token_key not in repr(s)
    finally:
        get_gmail_settings.cache_clear()
