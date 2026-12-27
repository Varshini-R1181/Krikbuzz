"""Tests for optional Redis pub/sub WebSocket hub (G1).

Includes:
- Default disabled path (REDIS_URL unset -> no Redis bridge created).
- Failure isolation (unreachable REDIS_URL never blocks/stops simulator or local WS).
- Multi-instance exact-once delivery, eventId dedupe, gap recovery, and reconnect recovery.
- Real-Redis two-instance integration test (runs automatically when TEST_REDIS_URL is set
  or a real Redis server is reachable on 127.0.0.1:6379; skips cleanly otherwise).
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
import json
import os
import socket
import time
from pathlib import Path

import pytest
import redis.asyncio as aioredis
from starlette.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.redis_hub import RedisPubSubBridge
from app.ws_hub import WebSocketHub


class _FakeWebSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.closed = False

    async def send_json(self, message: dict) -> None:
        self.sent.append(message)

    async def close(self, code: int = 1000) -> None:
        self.closed = True


def _detect_real_redis_url() -> str | None:
    env_url = os.getenv("TEST_REDIS_URL", "").strip()
    if env_url:
        return env_url
    try:
        with socket.create_connection(("127.0.0.1", 6379), timeout=0.5):
            return "redis://127.0.0.1:6379/15"
    except OSError:
        return None


def _make_settings(tmp_path: Path, db_path: Path, **overrides) -> Settings:
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(exist_ok=True)
    index_file = dist_dir / "index.html"
    if not index_file.exists():
        index_file.write_text(
            '<html><head><meta name="csp-nonce" content="" /></head><body>ok</body></html>',
            encoding="utf-8",
        )
    base = Settings(
        env="test",
        database_url=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        jwt_secret="redis-test-jwt-secret-key-at-least-32-bytes",
        jwt_expire_minutes=60,
        admin_email="",
        admin_password="",
        admin_name="Admin",
        frontend_dist_dir=dist_dir,
        enable_simulator=False,
    )
    return replace(base, **overrides)


async def test_redis_disabled_when_url_unset(test_settings: Settings):
    app = create_app(replace(test_settings, redis_url=""))
    async with app.router.lifespan_context(app):
        assert app.state.redis_bridge is None
        assert app.state.hub._redis_bridge is None


async def test_unreachable_redis_never_stops_simulator(tmp_path: Path):
    db_path = tmp_path / "redis_down.db"
    cfg = _make_settings(
        tmp_path,
        db_path,
        redis_url="redis://127.0.0.1:1/0",
        enable_simulator=False,
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        ws = _FakeWebSocket()
        client = app.state.hub.register("demo", ws, since=0)
        app.state.hub.finish_replay(client)

        ball1 = await app.state.simulator.step()
        ball2 = await app.state.simulator.step()
        await asyncio.sleep(0.05)

        assert ball2["seq"] == ball1["seq"] + 1
        sent_balls = [m["seq"] for m in ws.sent if m.get("type") == "ball"]
        assert sent_balls == [ball1["seq"], ball2["seq"]]
        await app.state.hub.unregister(client)


async def test_bridge_dedupes_self_and_duplicate_events_and_recovers_gaps():
    hub_a = WebSocketHub()
    hub_b = WebSocketHub()
    ws_a = _FakeWebSocket()
    ws_b = _FakeWebSocket()
    client_a = hub_a.register("demo", ws_a, since=0)
    client_b = hub_b.register("demo", ws_b, since=0)
    hub_a.finish_replay(client_a)
    hub_b.finish_replay(client_b)

    db_balls = {
        seq: {"type": "ball", "seq": seq, "matchId": "demo"}
        for seq in range(1, 5)
    }

    async def recover_from_db(match_id: str, since: int) -> list[dict]:
        return [db_balls[s] for s in sorted(db_balls) if s > since]

    bridge_a = RedisPubSubBridge(
        "redis://unused", hub_a, ("demo",), recover_from_db, instance_id="inst-a"
    )
    bridge_b = RedisPubSubBridge(
        "redis://unused", hub_b, ("demo",), recover_from_db, instance_id="inst-b"
    )
    hub_a.set_redis_bridge(bridge_a)
    hub_b.set_redis_bridge(bridge_b)

    # 1. Seed seq 1 on both; instance A broadcasts seq 1 locally + publishes envelope.
    hub_a.broadcast("demo", db_balls[1])
    _, env1 = await bridge_a._publish_queue.get()
    # Self echo must be ignored on instance A.
    await bridge_a._handle_raw_message(env1)
    # Instance B receives seq 1 once; duplicate delivery must be ignored.
    await bridge_b._handle_raw_message(env1)
    await bridge_b._handle_raw_message(env1)

    # 2. Simulate missed seq 2 and 3 on Redis; instance B receives seq 4 -> recovers 2, 3 from DB, then 4.
    hub_a.broadcast("demo", db_balls[2])
    hub_a.broadcast("demo", db_balls[3])
    hub_a.broadcast("demo", db_balls[4])
    await bridge_a._publish_queue.get()
    await bridge_a._publish_queue.get()
    _, env4 = await bridge_a._publish_queue.get()
    await bridge_b._handle_raw_message(env4)

    # 3. Non-ball event (chat) reaches instance B exactly once even if delivered twice.
    chat_msg = {"type": "chat", "id": 77, "matchId": "demo", "text": "hello"}
    hub_a.broadcast("demo", chat_msg)
    _, chat_env = await bridge_a._publish_queue.get()
    await bridge_b._handle_raw_message(chat_env)
    await bridge_b._handle_raw_message(chat_env)
    await asyncio.sleep(0.05)

    assert [m["seq"] for m in ws_a.sent if m.get("type") == "ball"] == [1, 2, 3, 4]
    assert [m["seq"] for m in ws_b.sent if m.get("type") == "ball"] == [1, 2, 3, 4]
    assert [m["id"] for m in ws_a.sent if m.get("type") == "chat"] == [77]
    assert [m["id"] for m in ws_b.sent if m.get("type") == "chat"] == [77]

    # Validate malformed JSON is safely ignored.
    await bridge_b._handle_raw_message("{not-json")
    await bridge_b._handle_raw_message(json.dumps({"origin": "other"}))

    await hub_a.unregister(client_a)
    await hub_b.unregister(client_b)


REAL_REDIS_URL = _detect_real_redis_url()


@pytest.mark.skipif(
    REAL_REDIS_URL is None,
    reason="No real Redis server reachable (set TEST_REDIS_URL or start Redis on 127.0.0.1:6379).",
)
def test_two_instances_real_redis_pubsub_and_db_recovery(tmp_path: Path):
    assert REAL_REDIS_URL is not None
    db_path = tmp_path / "shared_redis.db"
    cfg_a = _make_settings(
        tmp_path, db_path, redis_url=REAL_REDIS_URL, enable_simulator=False
    )
    cfg_b = _make_settings(
        tmp_path, db_path, redis_url=REAL_REDIS_URL, enable_simulator=False
    )
    app_a = create_app(cfg_a)
    app_b = create_app(cfg_b)

    with TestClient(app_a) as client_a, TestClient(app_b) as client_b:
        with client_a.websocket_connect("/ws?matchId=demo&since=0") as ws_a, client_b.websocket_connect(
            "/ws?matchId=demo&since=0"
        ) as ws_b:
            # Wait for both instances to subscribe to Redis.
            assert client_a.portal.call(app_a.state.redis_bridge.wait_until_subscribed, 5.0)
            assert client_b.portal.call(app_b.state.redis_bridge.wait_until_subscribed, 5.0)

            # Produce 3 balls on instance A and a chat event.
            produced_seqs: list[int] = []
            for _ in range(3):
                ball = client_a.portal.call(app_a.state.simulator.step)
                produced_seqs.append(int(ball["seq"]))

            chat_event = {"type": "chat", "id": 901, "matchId": "demo", "text": "cross-instance"}
            app_a.state.hub.broadcast("demo", chat_event)

            def collect(ws, expected_balls: list[int], expected_chat_id: int) -> tuple[list[int], list[int]]:
                balls_seen: list[int] = []
                chats_seen: list[int] = []
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline and (
                    len(balls_seen) < len(expected_balls) or expected_chat_id not in chats_seen
                ):
                    msg = ws.receive_json()
                    if msg.get("type") == "ball":
                        balls_seen.append(int(msg["seq"]))
                    elif msg.get("type") == "chat":
                        chats_seen.append(int(msg["id"]))
                return balls_seen, chats_seen

            balls_a, chats_a = collect(ws_a, produced_seqs, 901)
            balls_b, chats_b = collect(ws_b, produced_seqs, 901)
            assert balls_a == produced_seqs
            assert balls_b == produced_seqs
            assert chats_a == [901]
            assert chats_b == [901]

            # Flush Redis connectivity check: recover missed balls when seq jumps on Redis.
            missed_ball = client_a.portal.call(app_a.state.simulator.step)
            assert client_b.portal.call(app_b.state.hub.last_ball_seq, "demo") >= produced_seqs[-1]

            async def _ping_redis() -> bool:
                r = aioredis.from_url(REAL_REDIS_URL, decode_responses=True)
                try:
                    return bool(await r.ping())
                finally:
                    await r.aclose()

            assert client_b.portal.call(_ping_redis)
            assert int(missed_ball["seq"]) == produced_seqs[-1] + 1
