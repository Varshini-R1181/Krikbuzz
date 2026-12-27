import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.cricket import TEAMS_BY_MATCH
from app.rate_limit import SlidingWindowRateLimiter, read_client_ip
from app.simulator import get_match_balls_window

logger = logging.getLogger(__name__)
router = APIRouter(tags=["ws"])

MAX_WS_PER_IP = 100  # Allows 50+ test clients from one IP while stopping floods.
MAX_WS_TOTAL = 500
MAX_WS_INBOUND_CHARS = 1024
_INBOUND_MSG_LIMITER = SlidingWindowRateLimiter(max_requests=10, window_seconds=10.0)


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    match_id = websocket.query_params.get("matchId", "").strip()
    raw_since = websocket.query_params.get("since", "0").strip()

    if len(raw_since) > 32:
        await websocket.close(code=1008, reason="Invalid since parameter")
        return

    try:
        since = max(0, int(raw_since)) if raw_since else 0
    except ValueError:
        await websocket.close(code=1008, reason="Invalid since parameter")
        return

    if match_id not in TEAMS_BY_MATCH:
        await websocket.close(code=1008, reason="Unknown matchId")
        return

    hub = websocket.app.state.hub
    client_ip = read_client_ip(websocket.headers, websocket.client)
    ip_counts: dict[str, int] = getattr(websocket.app.state, "ws_ip_counts", {})
    if hub.client_count() >= MAX_WS_TOTAL or ip_counts.get(client_ip, 0) >= MAX_WS_PER_IP:
        await websocket.close(code=1008, reason="Too many connections")
        return

    await websocket.accept()
    session_factory = websocket.app.state.session_factory
    ip_counts[client_ip] = ip_counts.get(client_ip, 0) + 1
    conn_key = f"ws:{client_ip}:{id(websocket)}"

    # 1. Register synchronously in buffering mode before any await.
    client = hub.register(match_id, websocket, since)
    try:
        # 2. Query and enqueue retained balls after `since`.
        replay_balls, min_retained_seq, truncated = await get_match_balls_window(
            session_factory, match_id, since
        )
        if truncated:
            # Non-ball control event (no "seq") telling the client to reload and show a notice.
            ok = await hub.enqueue_replay(
                client,
                {
                    "type": "resync",
                    "reason": "stale_since",
                    "minRetainedSeq": min_retained_seq,
                },
            )
            if not ok:
                return
        for ball in replay_balls:
            ok = await hub.enqueue_replay(client, ball)
            if not ok:
                return

        # 3. Flush buffered live messages synchronously, dropping duplicates.
        hub.finish_replay(client)

        # 4. Stay connected until disconnect, abuse, or stalled client.
        while not client.closed:
            try:
                data = await websocket.receive_text()
            except WebSocketDisconnect:
                break
            except Exception as exc:
                logger.debug("WebSocket receive loop ended for %s (%s)", match_id, type(exc).__name__)
                break

            if len(data) > MAX_WS_INBOUND_CHARS:
                await websocket.close(code=1009, reason="Message too big")
                break
            if not _INBOUND_MSG_LIMITER.allow(conn_key):
                await websocket.close(code=1008, reason="Rate limit exceeded")
                break
    finally:
        remaining = ip_counts.get(client_ip, 1) - 1
        if remaining <= 0:
            ip_counts.pop(client_ip, None)
        else:
            ip_counts[client_ip] = remaining
        await hub.unregister(client)
