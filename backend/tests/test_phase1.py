from datetime import datetime, timedelta, timezone

import jwt
import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.config import load_settings
from app.db import normalize_database_url
from app.main import seed_admin
from app.models import Prediction, User


async def signup_user(client, email="fan@example.com", password="password123", name="Test Fan", **extra):
    payload = {"email": email, "password": password, "name": name, **extra}
    return await client.post("/api/auth/signup", json=payload)


async def test_health_does_not_touch_database(app, client):
    # Break the session factory on purpose to prove /api/health never calls the DB.
    app.state.session_factory = None
    res = await client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


async def test_health_head_does_not_touch_database(app, client):
    app.state.session_factory = None
    res = await client.head("/api/health")
    assert res.status_code == 200
    assert res.content == b""


async def test_signup_and_login_happy_path(client):
    res = await signup_user(client, email="  Virat@Example.COM ", name="  Virat  ")
    assert res.status_code == 201
    data = res.json()
    assert isinstance(data["token"], str) and len(data["token"]) > 10
    assert data["user"]["email"] == "virat@example.com"
    assert data["user"]["name"] == "Virat"
    assert data["user"]["role"] == "fan"
    assert "pw_hash" not in data["user"]

    login_res = await client.post(
        "/api/auth/login",
        json={"email": "VIRAT@example.com", "password": "password123"},
    )
    assert login_res.status_code == 200
    login_data = login_res.json()
    assert login_data["user"] == data["user"]
    assert isinstance(login_data["token"], str)


async def test_signup_duplicate_email_returns_409(client):
    first = await signup_user(client, email="dup@example.com")
    assert first.status_code == 201
    second = await signup_user(client, email="DUP@example.com")
    assert second.status_code == 409


async def test_signup_cannot_escalate_role_to_admin(client):
    res = await signup_user(client, email="hacker@example.com", role="admin")
    assert res.status_code == 201
    assert res.json()["user"]["role"] == "fan"

    token = res.json()["token"]
    sim_res = await client.post(
        "/api/matches/demo/simulate",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert sim_res.status_code == 403


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email", "password": "password123", "name": "Fan"},
        {"email": "a@example.com", "password": "123", "name": "Fan"},
        {"email": "a@example.com", "password": "password123", "name": "   "},
        {"email": "a@example.com", "password": "x" * 73, "name": "Fan"},
    ],
)
async def test_signup_invalid_input_returns_422(client, payload):
    res = await client.post("/api/auth/signup", json=payload)
    assert res.status_code == 422


async def test_login_bad_credentials_returns_401(client):
    await signup_user(client, email="real@example.com", password="correct-password")
    wrong_pw = await client.post(
        "/api/auth/login",
        json={"email": "real@example.com", "password": "wrong-password"},
    )
    unknown = await client.post(
        "/api/auth/login",
        json={"email": "missing@example.com", "password": "correct-password"},
    )
    assert wrong_pw.status_code == 401
    assert unknown.status_code == 401


async def test_seeded_admin_login_and_role_enforcement(app, client, test_settings):
    # Re-running admin seed must be idempotent.
    await seed_admin(app.state.session_factory, test_settings)

    admin_login = await client.post(
        "/api/auth/login",
        json={"email": test_settings.admin_email, "password": test_settings.admin_password},
    )
    assert admin_login.status_code == 200
    assert admin_login.json()["user"]["role"] == "admin"
    admin_token = admin_login.json()["token"]

    # Admin passes role guard and delivers one simulated ball.
    admin_sim = await client.post(
        "/api/matches/demo/simulate",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_sim.status_code == 200
    assert admin_sim.json()["type"] == "ball"
    assert admin_sim.json()["seq"] == 1

    # Fan gets 403.
    fan = await signup_user(client, email="regular@example.com")
    fan_token = fan.json()["token"]
    fan_sim = await client.post(
        "/api/matches/demo/simulate",
        headers={"Authorization": f"Bearer {fan_token}"},
    )
    assert fan_sim.status_code == 403

    # Unauthenticated gets 401.
    anon_sim = await client.post("/api/matches/demo/simulate")
    assert anon_sim.status_code == 401


async def test_bearer_auth_rejects_bad_expired_tampered_and_missing_user_tokens(client, test_settings):
    no_auth = await client.get("/api/auth/me")
    assert no_auth.status_code == 401

    basic_auth = await client.get("/api/auth/me", headers={"Authorization": "Basic abc123"})
    assert basic_auth.status_code == 401

    malformed = await client.get("/api/auth/me", headers={"Authorization": "Bearer not.a.jwt"})
    assert malformed.status_code == 401

    tampered_token = jwt.encode(
        {"sub": "1", "exp": datetime.now(timezone.utc) + timedelta(minutes=10)},
        "wrong-secret-key-wrong-secret-key",
        algorithm="HS256",
    )
    tampered = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {tampered_token}"})
    assert tampered.status_code == 401

    expired_token = jwt.encode(
        {"sub": "1", "exp": datetime.now(timezone.utc) - timedelta(minutes=5)},
        test_settings.jwt_secret,
        algorithm="HS256",
    )
    expired = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert expired.status_code == 401

    ghost_token = jwt.encode(
        {"sub": "99999", "exp": datetime.now(timezone.utc) + timedelta(minutes=10)},
        test_settings.jwt_secret,
        algorithm="HS256",
    )
    ghost = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {ghost_token}"})
    assert ghost.status_code == 401


async def test_schema_tables_and_prediction_uniqueness(app):
    async with app.state.engine.connect() as conn:
        tables = await conn.run_sync(lambda sync_conn: set(inspect(sync_conn).get_table_names()))
    assert {"users", "balls", "commentary", "predictions", "chat"}.issubset(tables)

    async with app.state.session_factory() as session:
        user = User(email="pred@example.com", pw_hash="hash", name="Predictor", role="fan")
        session.add(user)
        await session.flush()

        session.add(
            Prediction(user_id=user.id, match_id="demo", cycle=1, innings=1, over=2, bucket="6-10")
        )
        await session.commit()

        session.add(
            Prediction(user_id=user.id, match_id="demo", cycle=1, innings=1, over=2, bucket="11+")
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()


def test_normalize_database_url_for_supabase():
    url, args = normalize_database_url("postgres://user:pass@aws-0.pooler.supabase.com:5432/postgres?sslmode=require")
    assert url == "postgresql+asyncpg://user:pass@aws-0.pooler.supabase.com:5432/postgres"
    assert args["ssl"] == "require"
    assert args["statement_cache_size"] == 0

    url2, args2 = normalize_database_url("postgresql://user:pass@host:5432/db")
    assert url2 == "postgresql+asyncpg://user:pass@host:5432/db"
    assert args2["statement_cache_size"] == 0

    sqlite_url, sqlite_args = normalize_database_url("sqlite+aiosqlite:///./local.db")
    assert sqlite_url == "sqlite+aiosqlite:///./local.db"
    assert sqlite_args == {}


def test_production_requires_jwt_secret(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        load_settings()


async def test_spa_serving_and_api_404(client):
    root = await client.get("/")
    assert root.status_code == 200
    assert "Krikbuzz Test SPA" in root.text
    assert root.headers.get("cache-control") == "no-cache"

    deep = await client.get("/matches/demo")
    assert deep.status_code == 200
    assert "Krikbuzz Test SPA" in deep.text
    assert deep.headers.get("cache-control") == "no-cache"

    for public_path in ("/privacy", "/privacy/", "/terms", "/terms/"):
        page = await client.get(public_path)
        assert page.status_code == 200
        assert "Krikbuzz Test SPA" in page.text
        assert page.headers.get("cache-control") == "no-cache"

    asset = await client.get("/assets/app.js")
    assert asset.status_code == 200
    assert "console.log('ok')" in asset.text

    missing_api = await client.get("/api/does-not-exist")
    assert missing_api.status_code == 404
    assert missing_api.json() == {"detail": "Not found"}

    traversal = await client.get("/%2e%2e/secret.txt")
    assert "top-secret" not in traversal.text
