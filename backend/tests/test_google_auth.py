import time
from dataclasses import replace

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app

TEST_GOOGLE_CLIENT_ID = "1234567890-test.apps.googleusercontent.com"


def _valid_claims(**overrides):
    base = {
        "sub": "google-sub-1001",
        "email": "Riya.Fan@Example.com",
        "email_verified": True,
        "name": "Riya Fan",
        "aud": TEST_GOOGLE_CLIENT_ID,
        "iss": "https://accounts.google.com",
        "exp": int(time.time()) + 3600,
    }
    base.update(overrides)
    return base


@pytest.fixture
async def google_app(test_settings: Settings):
    cfg = replace(test_settings, google_client_id=TEST_GOOGLE_CLIENT_ID)
    application = create_app(cfg)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def google_client(google_app):
    transport = ASGITransport(app=google_app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


async def test_auth_config_and_csp_when_disabled(client):
    res = await client.get("/api/auth/config")
    assert res.status_code == 200
    assert res.json() == {"googleClientId": None}

    csp = res.headers.get("content-security-policy") or ""
    assert "accounts.google.com" not in csp
    assert "frame-src 'none'" in csp

    post_res = await client.post("/api/auth/google", json={"credential": "a-fake-token-value"})
    assert post_res.status_code == 503


async def test_auth_config_and_csp_when_enabled(google_client):
    res = await google_client.get("/api/auth/config")
    assert res.status_code == 200
    assert res.json() == {"googleClientId": TEST_GOOGLE_CLIENT_ID}

    csp = res.headers.get("content-security-policy") or ""
    assert "script-src 'self' https://accounts.google.com/gsi/client" in csp
    assert "style-src 'self' https://accounts.google.com/gsi/style 'nonce-" in csp
    assert "'unsafe-inline'" not in csp
    assert "connect-src 'self' ws: wss: https://accounts.google.com/gsi/" in csp
    assert "frame-src https://accounts.google.com/gsi/" in csp

    page = await google_client.get("/")
    assert page.status_code == 200
    page_csp = page.headers.get("content-security-policy") or ""
    assert "style-src 'self' https://accounts.google.com/gsi/style 'nonce-" in page_csp
    assert "'unsafe-inline'" not in page_csp
    marker = "'nonce-"
    nonce = page_csp.split(marker, 1)[1].split("'", 1)[0]
    assert nonce
    assert f'<meta name="csp-nonce" content="{nonce}" />' in page.text


async def test_google_login_creates_fan_and_reuses_account(google_client, monkeypatch):
    def fake_verify(token, request_obj, audience):
        assert token == "valid-google-id-token"
        assert audience == TEST_GOOGLE_CLIENT_ID
        return _valid_claims()

    monkeypatch.setattr("app.google_auth.id_token.verify_oauth2_token", fake_verify)

    first = await google_client.post("/api/auth/google", json={"credential": "valid-google-id-token"})
    assert first.status_code == 200
    data = first.json()
    assert isinstance(data["token"], str) and len(data["token"]) > 10
    assert data["user"]["email"] == "riya.fan@example.com"
    assert data["user"]["name"] == "Riya Fan"
    assert data["user"]["role"] == "fan"
    assert "pw_hash" not in data["user"]

    # Token works on protected endpoint /api/auth/me.
    me = await google_client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {data['token']}"},
    )
    assert me.status_code == 200
    assert me.json() == data["user"]

    # Returning Google login reuses the exact same account ID.
    second = await google_client.post("/api/auth/google", json={"credential": "valid-google-id-token"})
    assert second.status_code == 200
    assert second.json()["user"]["id"] == data["user"]["id"]

    # Password login must fail for Google-only accounts.
    pw_try = await google_client.post(
        "/api/auth/login",
        json={"email": "riya.fan@example.com", "password": "google:google-sub-1001"},
    )
    assert pw_try.status_code == 401


async def test_google_login_does_not_auto_link_password_account(google_client, monkeypatch):
    signup = await google_client.post(
        "/api/auth/signup",
        json={"email": "existing@example.com", "password": "StrongPassword123", "name": "Existing Fan"},
    )
    assert signup.status_code == 201

    monkeypatch.setattr(
        "app.google_auth.id_token.verify_oauth2_token",
        lambda token, req, aud: _valid_claims(email="existing@example.com", sub="google-sub-2002"),
    )

    res = await google_client.post("/api/auth/google", json={"credential": "valid-google-id-token"})
    assert res.status_code == 409
    assert "password" in res.json()["detail"].lower()

    # Password login still works unchanged.
    login_res = await google_client.post(
        "/api/auth/login",
        json={"email": "existing@example.com", "password": "StrongPassword123"},
    )
    assert login_res.status_code == 200
    assert set(login_res.json().keys()) == {"token", "user"}


@pytest.mark.parametrize(
    "claims,expected_snippet",
    [
        (_valid_claims(aud="wrong-client-id.apps.googleusercontent.com"), "audience"),
        (_valid_claims(iss="https://evil.example.com"), "issuer"),
        (_valid_claims(exp=int(time.time()) - 10), "expired"),
        (_valid_claims(email_verified=False), "verified"),
        (_valid_claims(email_verified="true"), "verified"),
    ],
)
async def test_google_login_rejects_bad_claims(google_client, monkeypatch, claims, expected_snippet):
    monkeypatch.setattr(
        "app.google_auth.id_token.verify_oauth2_token",
        lambda token, req, aud: claims,
    )
    res = await google_client.post("/api/auth/google", json={"credential": "some-id-token-value"})
    assert res.status_code == 401
    assert expected_snippet in res.json()["detail"].lower()


async def test_google_login_rejects_bad_signature(google_client, monkeypatch):
    def fake_bad_sig(token, req, aud):
        raise ValueError("Signature verification failed")

    monkeypatch.setattr("app.google_auth.id_token.verify_oauth2_token", fake_bad_sig)
    res = await google_client.post("/api/auth/google", json={"credential": "tampered-id-token"})
    assert res.status_code == 401


async def test_google_login_sanitizes_html_display_name(google_client, monkeypatch):
    monkeypatch.setattr(
        "app.google_auth.id_token.verify_oauth2_token",
        lambda token, req, aud: _valid_claims(
            sub="google-sub-3003",
            email="clean.user@example.com",
            name="<script>alert(1)</script>",
        ),
    )
    res = await google_client.post("/api/auth/google", json={"credential": "valid-google-id-token"})
    assert res.status_code == 200
    assert "<script>" not in res.json()["user"]["name"]
    assert res.json()["user"]["name"] == "clean.user"
    assert res.json()["user"]["role"] == "fan"


async def test_google_login_rejects_different_sub_for_same_google_email(google_client, monkeypatch):
    monkeypatch.setattr(
        "app.google_auth.id_token.verify_oauth2_token",
        lambda token, req, aud: _valid_claims(sub="sub-first", email="one@example.com"),
    )
    first = await google_client.post("/api/auth/google", json={"credential": "token-first-user"})
    assert first.status_code == 200

    monkeypatch.setattr(
        "app.google_auth.id_token.verify_oauth2_token",
        lambda token, req, aud: _valid_claims(sub="sub-second", email="one@example.com"),
    )
    second = await google_client.post("/api/auth/google", json={"credential": "token-second-user"})
    assert second.status_code == 409
