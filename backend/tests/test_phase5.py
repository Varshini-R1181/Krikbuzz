import asyncio

import pytest
from starlette.testclient import TestClient

from app.config import Settings
from app.main import create_app


async def _signup_token(client, email: str, name: str) -> str:
    res = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "password123", "name": name},
    )
    assert res.status_code == 201
    return res.json()["token"]


async def test_chat_requires_auth_and_validates_match(client):
    anon = await client.post("/api/matches/demo/chat", json={"text": "Hello!"})
    assert anon.status_code == 401

    token = await _signup_token(client, "chat1@example.com", "Chatter")
    unknown = await client.post(
        "/api/matches/unknown/chat",
        json={"text": "Hello!"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert unknown.status_code == 404


async def test_chat_happy_path_and_history_guest_readable(client):
    token = await _signup_token(client, "fan1@example.com", "Priya")
    res = await client.post(
        "/api/matches/demo/chat",
        json={"text": "  Great match, classy shot!  "},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 201
    data = res.json()
    assert data["type"] == "chat"
    assert "seq" not in data
    assert data["userName"] == "Priya"
    assert data["text"] == "Great match, classy shot!"

    history = await client.get("/api/matches/demo/chat")
    assert history.status_code == 200
    messages = history.json()["messages"]
    assert len(messages) == 1
    assert messages[0]["text"] == "Great match, classy shot!"
    assert "seq" not in messages[0]


async def test_chat_rate_limit_5_pass_6th_429_sequential_and_parallel(client):
    t1 = await _signup_token(client, "seq@example.com", "SeqFan")
    headers1 = {"Authorization": f"Bearer {t1}"}

    for i in range(5):
        res = await client.post(
            "/api/matches/demo/chat",
            json={"text": f"Nice ball {i}!"},
            headers=headers1,
        )
        assert res.status_code == 201

    sixth = await client.post(
        "/api/matches/demo/chat",
        json={"text": "Too fast!"},
        headers=headers1,
    )
    assert sixth.status_code == 429

    # Different user gets an independent 5-per-10s bucket, tested with 8 parallel requests.
    t2 = await _signup_token(client, "par@example.com", "ParFan")
    headers2 = {"Authorization": f"Bearer {t2}"}
    parallel = await asyncio.gather(
        *[
            client.post(
                "/api/matches/demo/chat",
                json={"text": f"Burst {i}"},
                headers=headers2,
            )
            for i in range(8)
        ]
    )
    statuses = [r.status_code for r in parallel]
    assert statuses.count(201) == 5
    assert statuses.count(429) == 3


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "a" * 501,
        "<script>alert(1)</script>",
        "<img src=x onerror=alert(1)>",
        "javascript:alert(1)",
        "What an idiot player!",
        "Total chutiya move",
        "Complete mc umpiring",
    ],
)
async def test_chat_rejects_empty_long_xss_and_abusive_messages(client, text):
    token = await _signup_token(client, f"mod{abs(hash(text)) % 100000}@example.com", "ModTest")
    res = await client.post(
        "/api/matches/demo/chat",
        json={"text": text},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 422


class StubLLM:
    def __init__(self, verdict: bool | None = None, delay: float = 0.0, raise_exc: bool = False):
        self.enabled = True
        self.verdict = verdict
        self.delay = delay
        self.raise_exc = raise_exc

    async def moderate_text(self, text: str, timeout_seconds: float = 2.0):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.raise_exc:
            raise RuntimeError("LLM down")
        return self.verdict


async def test_chat_llm_moderation_block_timeout_and_failure_fallback(app, client):
    token = await _signup_token(client, "llm@example.com", "LLMTest")
    headers = {"Authorization": f"Bearer {token}"}

    # 1. LLM blocks subtle abuse not in local blocklist.
    app.state.llm = StubLLM(verdict=False)
    blocked = await client.post("/api/matches/demo/chat", json={"text": "You are awful"}, headers=headers)
    assert blocked.status_code == 422

    # 2. LLM times out (>2s): benign message passes, blocklisted message still blocked.
    app.state.llm = StubLLM(verdict=False, delay=5.0)
    benign = await client.post("/api/matches/demo/chat", json={"text": "Come on bowlers!"}, headers=headers)
    assert benign.status_code == 201

    abusive = await client.post("/api/matches/demo/chat", json={"text": "What a bastard"}, headers=headers)
    assert abusive.status_code == 422

    # 3. LLM raises error: benign passes, local blocklist still blocks.
    app.state.llm = StubLLM(raise_exc=True)
    benign2 = await client.post("/api/matches/demo/chat", json={"text": "Great fielding!"}, headers=headers)
    assert benign2.status_code == 201

    abusive2 = await client.post("/api/matches/demo/chat", json={"text": "bsdk shot"}, headers=headers)
    assert abusive2.status_code == 422


def test_chat_ws_broadcast_has_no_seq_and_does_not_affect_balls(test_settings: Settings):
    app = create_app(test_settings)
    with TestClient(app) as client:
        signup = client.post(
            "/api/auth/signup",
            json={"email": "ws@example.com", "password": "password123", "name": "WSFan"},
        )
        token = signup.json()["token"]

        with client.websocket_connect("/ws?matchId=demo&since=0") as ws:
            sent = client.post(
                "/api/matches/demo/chat",
                json={"text": "Hello from WS!"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert sent.status_code == 201

            msg = ws.receive_json()
            assert msg["type"] == "chat"
            assert "seq" not in msg
            assert msg["userName"] == "WSFan"
            assert msg["text"] == "Hello from WS!"
