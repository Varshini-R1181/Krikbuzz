"""Optional Redis pub/sub bridge for cross-instance WebSocket fan-out (SPEC G1).

Only created when REDIS_URL is configured.
- Publishing is non-blocking (bounded asyncio.Queue + background task), so Redis
  outages or slowness never block or stop the simulator or local WebSocket delivery.
- Messages are wrapped with an origin instance ID and event ID so every event is
  delivered exactly once per instance (self-messages skipped, duplicate eventIds
  suppressed via a bounded OrderedDict).
- After a Redis disconnect (or when a ball sequence gap is noticed), missed balls
  are recovered from the database in ascending seq order and fanned out locally
  through WebSocketHub (which keeps per-client queues and seq deduplication).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

import redis.asyncio as aioredis
from redis.exceptions import RedisError

from app.ws_hub import WebSocketHub, _safe_log_value

logger = logging.getLogger(__name__)

CHANNEL_PREFIX = "krikbuzz:match:"
MAX_PUBLISH_QUEUE_SIZE = 500
MAX_SEEN_EVENTS = 2_000
RECONNECT_BASE_SECONDS = 0.25
RECONNECT_MAX_SECONDS = 5.0

RecoverMissedBallsFn = Callable[[str, int], Awaitable[list[dict[str, Any]]]]


def channel_for_match(match_id: str) -> str:
    return f"{CHANNEL_PREFIX}{match_id}"


class RedisPubSubBridge:
    def __init__(
        self,
        redis_url: str,
        hub: WebSocketHub,
        match_ids: Iterable[str],
        recover_missed_balls: RecoverMissedBallsFn,
        *,
        instance_id: str | None = None,
        max_publish_queue_size: int = MAX_PUBLISH_QUEUE_SIZE,
        max_seen_events: int = MAX_SEEN_EVENTS,
        reconnect_base_seconds: float = RECONNECT_BASE_SECONDS,
        reconnect_max_seconds: float = RECONNECT_MAX_SECONDS,
    ) -> None:
        self.redis_url = redis_url
        self.hub = hub
        self.match_ids = tuple(match_ids)
        self.recover_missed_balls = recover_missed_balls
        self.instance_id = instance_id or uuid.uuid4().hex
        self.reconnect_base_seconds = reconnect_base_seconds
        self.reconnect_max_seconds = reconnect_max_seconds
        self._max_seen_events = max_seen_events
        self._seen_events: OrderedDict[str, None] = OrderedDict()
        self._publish_queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue(
            maxsize=max_publish_queue_size
        )
        self._pub_task: asyncio.Task[None] | None = None
        self._sub_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._subscribed_event = asyncio.Event()
        self._pub_client: aioredis.Redis | None = None
        self._sub_client: aioredis.Redis | None = None
        self._drop_warned = False

    def start(self) -> None:
        self._stop_event.clear()
        if self._pub_task is None or self._pub_task.done():
            self._pub_task = asyncio.create_task(self._publisher_loop())
        if self._sub_task is None or self._sub_task.done():
            self._sub_task = asyncio.create_task(self._subscriber_loop())

    async def wait_until_subscribed(self, timeout: float = 5.0) -> bool:
        try:
            await asyncio.wait_for(self._subscribed_event.wait(), timeout=timeout)
            return True
        except TimeoutError:
            return False

    async def stop(self) -> None:
        self._stop_event.set()
        for attr in ("_pub_task", "_sub_task"):
            task = getattr(self, attr)
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                setattr(self, attr, None)
        await self._close_client("_pub_client")
        await self._close_client("_sub_client")

    async def _close_client(self, attr: str) -> None:
        client = getattr(self, attr)
        if client is not None:
            setattr(self, attr, None)
            with contextlib.suppress(Exception):
                await client.aclose()

    def enqueue_publish(self, match_id: str, message: dict[str, Any]) -> None:
        """Fire-and-forget enqueue; never blocks or raises into the caller."""
        if self._stop_event.is_set():
            return
        envelope = {
            "origin": self.instance_id,
            "eventId": uuid.uuid4().hex,
            "matchId": match_id,
            "message": message,
        }
        try:
            raw = json.dumps(envelope, separators=(",", ":"))
            self._publish_queue.put_nowait((channel_for_match(match_id), raw))
            self._drop_warned = False
        except asyncio.QueueFull:
            if not self._drop_warned:
                self._drop_warned = True
                logger.warning(
                    "Redis publish queue full for match %s; continuing with local fan-out",
                    _safe_log_value(match_id),
                )
        except (TypeError, ValueError) as exc:
            logger.warning(
                "Failed to serialize Redis message for match %s (%s)",
                _safe_log_value(match_id),
                type(exc).__name__,
            )

    def _record_event_id(self, event_id: str) -> bool:
        """Return True if event_id is new, False if already processed."""
        if event_id in self._seen_events:
            return False
        self._seen_events[event_id] = None
        while len(self._seen_events) > self._max_seen_events:
            self._seen_events.popitem(last=False)
        return True

    async def _recover_match(self, match_id: str) -> None:
        """Load missed balls newer than the lowest tracked seq from DB and fan out locally."""
        min_client_seq = self.hub.min_client_seq(match_id)
        if min_client_seq is not None:
            since = min_client_seq
        else:
            since = self.hub.last_ball_seq(match_id)
        try:
            missed = await self.recover_missed_balls(match_id, since)
        except Exception as exc:
            logger.warning(
                "DB recovery after Redis event failed for match %s (%s)",
                _safe_log_value(match_id),
                type(exc).__name__,
            )
            return

        for ball in missed:
            self.hub.broadcast_local(match_id, ball)

    async def _handle_raw_message(self, raw: str | bytes) -> None:
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            envelope = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError):
            return
        if not isinstance(envelope, dict):
            return

        origin = envelope.get("origin")
        if origin == self.instance_id:
            return

        event_id = envelope.get("eventId")
        if isinstance(event_id, str) and not self._record_event_id(event_id):
            return

        match_id = envelope.get("matchId")
        message = envelope.get("message")
        if not isinstance(match_id, str) or not isinstance(message, dict):
            return

        if message.get("type") == "ball":
            raw_seq = message.get("seq")
            if not isinstance(raw_seq, int) or raw_seq <= 0:
                return
            last_seq = self.hub.last_ball_seq(match_id)
            if last_seq > 0 and raw_seq > last_seq + 1:
                await self._recover_match(match_id)
            if raw_seq <= self.hub.last_ball_seq(match_id):
                return

        self.hub.broadcast_local(match_id, message)

    async def _publisher_loop(self) -> None:
        backoff = self.reconnect_base_seconds
        pending: tuple[str, str] | None = None
        while not self._stop_event.is_set():
            try:
                if self._pub_client is None:
                    self._pub_client = aioredis.from_url(
                        self.redis_url,
                        decode_responses=True,
                        socket_connect_timeout=3.0,
                        socket_timeout=3.0,
                    )
                if pending is None:
                    pending = await self._publish_queue.get()
                channel, payload = pending
                await self._pub_client.publish(channel, payload)
                pending = None
                backoff = self.reconnect_base_seconds
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError) as exc:
                logger.warning(
                    "Redis publish failed (%s); retrying in %.2fs",
                    type(exc).__name__,
                    backoff,
                )
                await self._close_client("_pub_client")
                # Drop stale pending ball/event on prolonged outage; subscribers recover balls from DB.
                pending = None
                await self._sleep_or_stop(backoff)
                backoff = min(self.reconnect_max_seconds, backoff * 2)

    async def _subscriber_loop(self) -> None:
        backoff = self.reconnect_base_seconds
        channels = [channel_for_match(match_id) for match_id in self.match_ids]
        had_connection_error = False

        while not self._stop_event.is_set():
            pubsub = None
            try:
                self._sub_client = aioredis.from_url(
                    self.redis_url,
                    decode_responses=True,
                    socket_connect_timeout=3.0,
                    socket_timeout=5.0,
                )
                pubsub = self._sub_client.pubsub(ignore_subscribe_messages=True)
                await pubsub.subscribe(*channels)
                self._subscribed_event.set()
                backoff = self.reconnect_base_seconds

                if had_connection_error:
                    logger.info("Redis subscriber reconnected; recovering missed balls from DB")
                    for match_id in self.match_ids:
                        await self._recover_match(match_id)
                    had_connection_error = False

                while not self._stop_event.is_set():
                    item = await pubsub.get_message(timeout=1.0)
                    if item is not None and item.get("type") == "message":
                        await self._handle_raw_message(item["data"])
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError) as exc:
                self._subscribed_event.clear()
                had_connection_error = True
                logger.warning(
                    "Redis subscriber disconnected (%s); retrying in %.2fs",
                    type(exc).__name__,
                    backoff,
                )
                await self._sleep_or_stop(backoff)
                backoff = min(self.reconnect_max_seconds, backoff * 2)
            finally:
                if pubsub is not None:
                    with contextlib.suppress(Exception):
                        await pubsub.aclose()
                await self._close_client("_sub_client")

    async def _sleep_or_stop(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
