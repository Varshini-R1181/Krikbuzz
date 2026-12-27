import asyncio
from dataclasses import replace
from hashlib import sha256
import time

import json

import httpx
import pytest
from sqlalchemy import text

from app.mailer import (
    BREVO_SEND_EMAIL_URL,
    BrevoMailer,
    MailDeliveryError,
    SMTPMailer,
    build_password_reset_mailer,
)


REQUESTED_MESSAGE = (
    "If an account exists for that email, password reset instructions will be sent."
)
INVALID_TOKEN_MESSAGE = "Invalid or expired password reset token."


class FakePasswordResetMailer:
    configured = True

    def __init__(self):
        self.deliveries = []
        self.fail = False

    def send_password_reset(self, email: str, token: str) -> None:
        if self.fail:
            raise MailDeliveryError("mail transport unavailable")
        self.deliveries.append((email, token))


async def create_fan(client, email="reset@example.com", password="original-password"):
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": password, "name": "Reset Fan"},
    )
    assert response.status_code == 201
    return response.json()


async def install_fake_mailer(app, configured=True):
    mailer = FakePasswordResetMailer()
    mailer.configured = configured
    app.state.password_reset_mailer = mailer
    return mailer


async def test_reset_request_is_non_enumerating_and_stores_only_token_hash(app, client):
    await create_fan(client)
    mailer = await install_fake_mailer(app)

    known = await client.post(
        "/api/auth/password-reset/request",
        json={"email": "RESET@example.com"},
    )
    unknown = await client.post(
        "/api/auth/password-reset/request",
        json={"email": "missing@example.com"},
    )

    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json() == {"message": REQUESTED_MESSAGE}
    assert len(mailer.deliveries) == 1
    recipient, token = mailer.deliveries[0]
    assert recipient == "reset@example.com"
    assert token not in known.text

    async with app.state.session_factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT token_hash, expires_at, used_at "
                    "FROM password_reset_tokens"
                )
            )
        ).one()
    assert row.token_hash == sha256(token.encode("utf-8")).hexdigest()
    assert len(row.token_hash) == 64
    assert int(time.time()) + 29 * 60 <= row.expires_at <= int(time.time()) + 30 * 60
    assert row.used_at is None


async def test_reset_token_changes_password_once_and_is_not_reusable(app, client):
    await create_fan(client)
    mailer = await install_fake_mailer(app)

    request = await client.post(
        "/api/auth/password-reset/request",
        json={"email": "reset@example.com"},
    )
    assert request.status_code == 202
    token = mailer.deliveries[0][1]

    confirm = await client.post(
        "/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "replacement-password"},
    )
    assert confirm.status_code == 200
    assert confirm.json() == {"message": "Password updated."}

    old_login = await client.post(
        "/api/auth/login",
        json={"email": "reset@example.com", "password": "original-password"},
    )
    new_login = await client.post(
        "/api/auth/login",
        json={"email": "reset@example.com", "password": "replacement-password"},
    )
    assert old_login.status_code == 401
    assert new_login.status_code == 200

    replay = await client.post(
        "/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "another-password"},
    )
    assert replay.status_code == 400
    assert replay.json() == {"detail": INVALID_TOKEN_MESSAGE}


async def test_reset_token_can_only_be_consumed_once_under_concurrency(app, client):
    await create_fan(client)
    mailer = await install_fake_mailer(app)
    await client.post(
        "/api/auth/password-reset/request",
        json={"email": "reset@example.com"},
    )
    token = mailer.deliveries[0][1]

    async def confirm(password: str):
        return await client.post(
            "/api/auth/password-reset/confirm",
            json={"token": token, "new_password": password},
        )

    responses = await asyncio.gather(
        confirm("first-password"), confirm("second-password")
    )
    assert sorted(response.status_code for response in responses) == [200, 400]


async def test_expired_reset_token_is_rejected(app, client):
    await create_fan(client)
    mailer = await install_fake_mailer(app)
    request = await client.post(
        "/api/auth/password-reset/request",
        json={"email": "reset@example.com"},
    )
    assert request.status_code == 202
    token = mailer.deliveries[0][1]

    async with app.state.session_factory() as session:
        await session.execute(
            text("UPDATE password_reset_tokens SET expires_at = 0")
        )
        await session.commit()

    response = await client.post(
        "/api/auth/password-reset/confirm",
        json={"token": token, "new_password": "replacement-password"},
    )
    assert response.status_code == 400
    assert response.json() == {"detail": INVALID_TOKEN_MESSAGE}


async def test_reset_request_surfaces_mail_failure_without_leaving_token(app, client):
    await create_fan(client)
    mailer = await install_fake_mailer(app)
    mailer.fail = True

    response = await client.post(
        "/api/auth/password-reset/request",
        json={"email": "reset@example.com"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Password reset email is temporarily unavailable."}
    async with app.state.session_factory() as session:
        count = (
            await session.execute(
                text("SELECT count(*) FROM password_reset_tokens")
            )
        ).scalar_one()
    assert count == 0


async def test_reset_request_is_unavailable_without_configured_mail(app, client):
    await create_fan(client)
    mailer = await install_fake_mailer(app, configured=False)

    known = await client.post(
        "/api/auth/password-reset/request",
        json={"email": "reset@example.com"},
    )
    unknown = await client.post(
        "/api/auth/password-reset/request",
        json={"email": "missing@example.com"},
    )

    assert known.status_code == unknown.status_code == 503
    assert known.json() == unknown.json()
    assert mailer.deliveries == []


async def test_reset_request_rate_limit_applies_equally_before_account_lookup(
    app, client
):
    await install_fake_mailer(app)
    responses = []
    for index in range(11):
        responses.append(
            await client.post(
                "/api/auth/password-reset/request",
                json={"email": f"unknown-{index}@example.com"},
            )
        )

    assert [response.status_code for response in responses[:10]] == [202] * 10
    assert responses[10].status_code == 429


async def test_reset_confirmation_rate_limit_applies_to_invalid_tokens(app, client):
    from app.rate_limit import SlidingWindowRateLimiter

    app.state.password_reset_confirm_ip_limiter = SlidingWindowRateLimiter(
        max_requests=2, window_seconds=60
    )
    responses = []
    for _ in range(3):
        responses.append(
            await client.post(
                "/api/auth/password-reset/confirm",
                json={"token": "x" * 43, "new_password": "replacement-password"},
            )
        )

    assert [response.status_code for response in responses] == [400, 400, 429]


def test_smtp_mailer_uses_tls_and_fake_transport_without_logging_token(
    test_settings, monkeypatch
):
    captured = {}

    class FakeSMTP:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def ehlo(self):
            captured["ehlo"] = captured.get("ehlo", 0) + 1

        def starttls(self, context):
            captured["tls"] = context

        def login(self, username, password):
            captured["login"] = (username, password)

        def send_message(self, message):
            captured["message"] = message

    monkeypatch.setattr("app.mailer.smtplib.SMTP", lambda *args, **kwargs: FakeSMTP())
    settings = replace(
        test_settings,
        smtp_host="smtp.example.test",
        smtp_username="test-user",
        smtp_password="test-password",
        smtp_from="noreply@example.test",
    )
    token = "one-time-test-reset-token"

    SMTPMailer(settings).send_password_reset("fan@example.test", token)

    assert captured["ehlo"] == 2
    assert captured["tls"] is not None
    assert captured["login"] == ("test-user", "test-password")
    assert captured["message"]["To"] == "fan@example.test"
    assert token in captured["message"].get_content()


def test_smtp_mailer_reports_missing_keys_without_values(test_settings):
    mailer = SMTPMailer(
        replace(
            test_settings,
            smtp_host="",
            smtp_from="",
            smtp_port=0,
            smtp_username="only-user",
            smtp_password="",
        )
    )
    assert mailer.configured is False
    issues = mailer.configuration_issues
    assert "SMTP_HOST" in issues
    assert "SMTP_FROM" in issues
    assert "SMTP_PORT" in issues
    assert "SMTP_USERNAME/SMTP_PASSWORD pair" in issues
    assert "only-user" not in " ".join(issues)


def test_smtp_mailer_uses_implicit_tls_on_port_465(test_settings, monkeypatch):
    captured = {}

    class FakeSMTPSSL:
        def __init__(self, host, port, timeout, context):
            captured["init"] = (host, port, timeout, context)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def ehlo(self):
            captured["ehlo"] = captured.get("ehlo", 0) + 1

        def login(self, username, password):
            captured["login"] = (username, password)

        def send_message(self, message):
            captured["message"] = message

    monkeypatch.setattr("app.mailer.smtplib.SMTP_SSL", FakeSMTPSSL)
    settings = replace(
        test_settings,
        smtp_host="smtp.example.test",
        smtp_port=465,
        smtp_username="test-user",
        smtp_password="test-password",
        smtp_from="noreply@example.test",
    )

    SMTPMailer(settings).send_password_reset("fan@example.test", "one-time-ssl-token")

    assert captured["init"][0] == "smtp.example.test"
    assert captured["init"][1] == 465
    assert captured["init"][3] is not None
    assert captured["login"] == ("test-user", "test-password")
    assert captured["message"]["To"] == "fan@example.test"


def test_brevo_mailer_sends_https_request_with_api_key_header(test_settings):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"messageId": "<msg-1>"})

    settings = replace(
        test_settings,
        brevo_api_key="xkeysib-test-secret",
        brevo_from="Krikbuzz App <verified@example.test>",
    )
    token = "one-time-brevo-reset-token"
    BrevoMailer(settings, transport=httpx.MockTransport(handler)).send_password_reset(
        "fan@example.test", token
    )

    assert len(seen) == 1
    req = seen[0]
    assert str(req.url) == BREVO_SEND_EMAIL_URL
    assert "xkeysib-test-secret" not in str(req.url)
    assert req.headers.get("api-key") == "xkeysib-test-secret"
    body = json.loads(req.content.decode("utf-8"))
    assert body["sender"] == {"name": "Krikbuzz App", "email": "verified@example.test"}
    assert body["to"] == [{"email": "fan@example.test"}]
    assert token in body["textContent"]


def test_brevo_mailer_reports_missing_keys_and_handles_http_errors(test_settings):
    unconfigured = BrevoMailer(
        replace(test_settings, brevo_api_key="", brevo_from="")
    )
    assert unconfigured.configured is False
    assert unconfigured.configuration_issues == ["BREVO_API_KEY", "BREVO_FROM"]

    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "unauthorized"})

    configured = BrevoMailer(
        replace(
            test_settings,
            brevo_api_key="xkeysib-test-secret",
            brevo_from="verified@example.test",
        ),
        transport=httpx.MockTransport(failing_handler),
    )
    with pytest.raises(MailDeliveryError) as exc_info:
        configured.send_password_reset("fan@example.test", "secret-reset-token")
    assert "xkeysib-test-secret" not in str(exc_info.value)
    assert "secret-reset-token" not in str(exc_info.value)


def test_build_password_reset_mailer_prefers_brevo_when_key_set(test_settings):
    brevo_cfg = replace(
        test_settings,
        brevo_api_key="xkeysib-test-key",
        brevo_from="verified@example.test",
    )
    assert isinstance(build_password_reset_mailer(brevo_cfg), BrevoMailer)
    assert isinstance(build_password_reset_mailer(test_settings), SMTPMailer)
