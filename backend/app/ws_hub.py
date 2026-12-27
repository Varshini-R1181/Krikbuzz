"""In-memory WebSocket hub with buffered replay and slow-client isolation (SPEC section 5).

Connect sequence (zero gaps, zero duplicates):
1. Register client with buffering=True (before any await).
2. Query retained balls with seq > since and enqueue them with bounded backpressure.
3. Synchronously switch buffering=False and flush replay_buffer, dropping ball seq <= last_sent_seq.
4. Live broadcasts use put_nowait; if a client's queue fills or send times out, disconnect it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


def _safe_log_value(value: Any, max_len: int = 64) -> str:
    """Strip CR/LF and non-printable control characters before logging request values."""
    cleaned = "".join(ch for ch in str(value) if 32 <= ord(ch) < 127)
    return cleaned[:max_len]


@dataclass(eq=False)
class ClientConnection:
    match_id: str
    websocket: WebSocket
    last_sent_seq: int
    queue: asyncio.Queue[dict[str, Any]]
    buffering: bool = True
    replay_buffer: list[dict[str, Any]] = field(default_factory=list)
    closed: bool = False
    sender_task: asyncio.Task[None] | None = None
    done_event: asyncio.Event = field(default_factory=asyncio.Event)


class WebSocketHub:
    def __init__(
        self,
        max_queue_size: int = 100,
        send_timeout_seconds: float = 2.0,
        max_replay_buffer_size: int = 500,
    ) -> None:
        self.max_queue_size = max_queue_size
        self.send_timeout_seconds = send_timeout_seconds
        self.max_replay_buffer_size = max_replay_buffer_size
        self._clients: dict[str, set[ClientConnection]] = defaultdict(set)
        self._last_ball_seq: dict[str, int] = {}
        self._redis_bridge: Any = None

    def set_redis_bridge(self, bridge: Any | None) -> None:
        self._redis_bridge = bridge

    def last_ball_seq(self, match_id: str) -> int:
        return self._last_ball_seq.get(match_id, 0)

    def min_client_seq(self, match_id: str) -> int | None:
        clients = [c.last_sent_seq for c in self._clients.get(match_id, ()) if not c.closed]
        return min(clients) if clients else None

    def seed_last_ball_seq(self, match_id: str, seq: int) -> None:
        if seq > self._last_ball_seq.get(match_id, 0):
            self._last_ball_seq[match_id] = seq

    def client_count(self, match_id: str | None = None) -> int:
        if match_id is not None:
            return len(self._clients.get(match_id, ()))
        return sum(len(group) for group in self._clients.values())

    def register(self, match_id: str, websocket: WebSocket, since: int) -> ClientConnection:
        """Synchronously register a client in buffering mode and start its sender task."""
        client = ClientConnection(
            match_id=match_id,
            websocket=websocket,
            last_sent_seq=since,
            queue=asyncio.Queue(maxsize=self.max_queue_size),
            buffering=True,
        )
        self._clients[match_id].add(client)
        client.sender_task = asyncio.create_task(self._sender_loop(client))
        return client

    async def enqueue_replay(self, client: ClientConnection, message: dict[str, Any]) -> bool:
        """Enqueue a replayed ball during initial sync (waits up to send_timeout for drain)."""
        if client.closed:
            return False
        try:
            await asyncio.wait_for(client.queue.put(message), timeout=self.send_timeout_seconds)
        except TimeoutError:
            logger.warning(
                "Disconnecting stalled client during replay for match %s",
                _safe_log_value(client.match_id),
            )
            self.disconnect(client, reason="slow client during replay")
            return False

        if message.get("type") == "ball":
            seq = int(message["seq"])
            if seq > client.last_sent_seq:
                client.last_sent_seq = seq
        return True

    def finish_replay(self, client: ClientConnection) -> None:
        """Synchronously switch from replay buffering to live mode without dropping or duplicating."""
        if client.closed:
            return
        client.buffering = False
        buffered = client.replay_buffer
        client.replay_buffer = []

        for message in buffered:
            if message.get("type") == "ball":
                seq = int(message["seq"])
                if seq <= client.last_sent_seq:
                    continue
                if not self._try_enqueue_live(client, message):
                    return
                client.last_sent_seq = seq
            else:
                if not self._try_enqueue_live(client, message):
                    return

    def broadcast(self, match_id: str, message: dict[str, Any]) -> None:
        """Non-blocking fan-out locally and (when configured) to Redis pub/sub."""
        self.broadcast_local(match_id, message)
        if self._redis_bridge is not None:
            self._redis_bridge.enqueue_publish(match_id, message)

    def broadcast_local(self, match_id: str, message: dict[str, Any]) -> None:
        """Non-blocking fan-out to local clients subscribed to `match_id`."""
        is_ball = message.get("type") == "ball"
        if is_ball:
            seq = int(message["seq"])
            if seq > self._last_ball_seq.get(match_id, 0):
                self._last_ball_seq[match_id] = seq

        clients = list(self._clients.get(match_id, ()))
        for client in clients:
            if client.closed:
                continue
            if client.buffering:
                if len(client.replay_buffer) >= self.max_replay_buffer_size:
                    logger.warning(
                        "Disconnecting client with overflowed replay buffer (%s)",
                        _safe_log_value(match_id),
                    )
                    self.disconnect(client, reason="replay buffer overflow")
                else:
                    client.replay_buffer.append(message)
            else:
                if is_ball:
                    seq = int(message["seq"])
                    if seq <= client.last_sent_seq:
                        continue
                    if self._try_enqueue_live(client, message):
                        client.last_sent_seq = seq
                else:
                    # Never filter commentary, chat, or control messages.
                    self._try_enqueue_live(client, message)

    def _try_enqueue_live(self, client: ClientConnection, message: dict[str, Any]) -> bool:
        try:
            client.queue.put_nowait(message)
            return True
        except asyncio.QueueFull:
            logger.warning(
                "Disconnecting slow client (queue full) for match %s",
                _safe_log_value(client.match_id),
            )
            self.disconnect(client, reason="client queue full")
            return False

    def disconnect(self, client: ClientConnection, reason: str = "closed") -> None:
        if client.closed:
            return
        client.closed = True
        group = self._clients.get(client.match_id)
        if group is not None:
            group.discard(client)
            if not group:
                self._clients.pop(client.match_id, None)
        client.done_event.set()
        if client.sender_task is not None and client.sender_task is not asyncio.current_task():
            client.sender_task.cancel()
        asyncio.create_task(self._safe_close(client.websocket, reason))

    async def unregister(self, client: ClientConnection) -> None:
        client.closed = True
        group = self._clients.get(client.match_id)
        if group is not None:
            group.discard(client)
            if not group:
                self._clients.pop(client.match_id, None)
        client.done_event.set()
        if client.sender_task is not None:
            client.sender_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await client.sender_task
        await self._safe_close(client.websocket, "disconnected")

    async def _sender_loop(self, client: ClientConnection) -> None:
        try:
            while not client.closed:
                message = await client.queue.get()
                await asyncio.wait_for(
                    client.websocket.send_json(message),
                    timeout=self.send_timeout_seconds,
                )
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.warning(
                "Client send failed for match %s (%s); disconnecting",
                _safe_log_value(client.match_id),
                type(exc).__name__,
            )
            self.disconnect(client, reason="send failed or timed out")

    async def _safe_close(self, websocket: WebSocket, reason: str) -> None:
        with contextlib.suppress(Exception):
            await websocket.close(code=1008 if "slow" in reason or "full" in reason else 1000)

    async def close_all(self) -> None:
        for group in list(self._clients.values()):
            for client in list(group):
                await self.unregister(client)
