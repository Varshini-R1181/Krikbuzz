import json

import httpx
import pytest
from starlette.testclient import TestClient

from app.config import Settings
from app.llm import LLMClient
from app.main import create_app
from app.routes import ws as ws_routes


async def test_failed_login_rate_limit_does_not_block_valid_logins(client):
    signup = await client.post(
        "/api/auth/signup",
        json={"email": "secuser@example.com", "password": "StrongPassword123", "name": "SecUser"},
    )
    assert signup.status_code == 201

    # Valid logins do NOT consume the failed-login budget.
    for _ in range(12):
        ok = await client.post(
            "/api/auth/login",
            json={"email": "secuser@example.com", "password": "StrongPassword123"},
        )
        assert ok.status_code == 200

    # 10 failed attempts return 401; the 11th returns 429.
    for _ in range(10):
        bad = await client.post(
            "/api/auth/login",
            json={"email": "secuser@example.com", "password": "wrong-password"},
        )
        assert bad.status_code == 401

    blocked = await client.post(
        "/api/auth/login",
        json={"email": "secuser@example.com", "password": "wrong-password"},
    )
    assert blocked.status_code == 429


async def test_signup_rate_limit_and_input_sanitization(client):
    bad_name = await client.post(
        "/api/auth/signup",
        json={"email": "xss@example.com", "password": "password123", "name": "<script>alert(1)</script>"},
    )
    assert bad_name.status_code == 422

    bad_pw_login = await client.post(
        "/api/auth/login",
        json={"email": "xss@example.com", "password": "p" * 129},
    )
    assert bad_pw_login.status_code == 422

    # 20 attempts total from this IP pass (first 2 were 422 before hitting the route, so 20 reach handler).
    for i in range(20):
        res = await client.post(
            "/api/auth/signup",
            json={"email": f"u{i}@example.com", "password": "password123", "name": f"User {i}"},
        )
        assert res.status_code == 201

    blocked = await client.post(
        "/api/auth/signup",
        json={"email": "u99@example.com", "password": "password123", "name": "TooMany"},
    )
    assert blocked.status_code == 429


async def test_security_headers_and_same_origin_cors(client):
    res = await client.get("/api/health", headers={"X-Forwarded-Proto": "https"})
    assert res.status_code == 200
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"
    assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert "microphone=(self)" in (res.headers.get("permissions-policy") or "")
    assert "max-age=31536000" in (res.headers.get("strict-transport-security") or "")

    csp = res.headers.get("content-security-policy") or ""
    assert "connect-src 'self' ws: wss:" in csp
    assert "worker-src 'self'" in csp
    assert "manifest-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "access-control-allow-origin" not in res.headers


def test_websocket_limits_message_size_flood_and_ip_cap(test_settings: Settings):
    app = create_app(test_settings)
    with TestClient(app) as client:
        # 50+ connections from one IP must be allowed.
        assert ws_routes.MAX_WS_PER_IP >= 50

        # Oversized inbound message (>1024 chars) closes connection.
        with client.websocket_connect("/ws?matchId=demo&since=0") as ws:
            ws.send_text("x" * 1025)
            with pytest.raises(Exception):
                ws.receive_text()

        # Abusive message flood (>10 messages in 10s) closes connection.
        with client.websocket_connect("/ws?matchId=demo&since=0") as ws:
            with pytest.raises(Exception):
                for _ in range(15):
                    ws.send_text("ping")
                ws.receive_text()

        # Per-IP cap rejects excess connection when count reaches limit.
        app.state.ws_ip_counts["testclient"] = ws_routes.MAX_WS_PER_IP
        try:
            with pytest.raises(Exception):
                with client.websocket_connect("/ws?matchId=demo&since=0"):
                    pass
        finally:
            app.state.ws_ip_counts.pop("testclient", None)


async def test_gemini_api_key_sent_in_header_not_url(tmp_path):
    seen: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "ALLOW"}]}}]},
        )

    settings = Settings(
        env="test",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'sec.db').as_posix()}",
        jwt_secret="x" * 32,
        jwt_expire_minutes=60,
        admin_email="",
        admin_password="",
        admin_name="Admin",
        frontend_dist_dir=tmp_path / "dist",
        enable_simulator=False,
        gemini_api_key="super-secret-gemini-key",
    )
    llm = LLMClient(settings, transport=httpx.MockTransport(handler))
    res = await llm.moderate_text("hello")
    assert res is True
    assert len(seen) == 1
    assert "super-secret-gemini-key" not in str(seen[0].url)
    assert seen[0].headers.get("x-goog-api-key") == "super-secret-gemini-key"


def test_ws_hub_log_value_strips_control_chars():
    from app.ws_hub import _safe_log_value

    raw = "demo\r\nFAKE_LOG_ENTRY\x00\x1b[31m"
    sanitized = _safe_log_value(raw)
    assert "\r" not in sanitized
    assert "\n" not in sanitized
    assert "\x00" not in sanitized
    assert "\x1b" not in sanitized
    assert sanitized.startswith("demoFAKE_LOG_ENTRY")
    assert len(_safe_log_value("a" * 200)) == 64
