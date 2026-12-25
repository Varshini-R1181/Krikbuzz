from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.cricket import TEAMS_BY_MATCH
from app.simulator import get_match_balls_since

router = APIRouter(tags=["ws"])


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    match_id = websocket.query_params.get("matchId", "").strip()
    raw_since = websocket.query_params.get("since", "0").strip()

    try:
        since = max(0, int(raw_since)) if raw_since else 0
    except ValueError:
        await websocket.close(code=1008, reason="Invalid since parameter")
        return

    if match_id not in TEAMS_BY_MATCH:
        await websocket.close(code=1008, reason="Unknown matchId")
        return

    await websocket.accept()
    hub = websocket.app.state.hub
    session_factory = websocket.app.state.session_factory

    # 1. Register synchronously in buffering mode before any await.
    client = hub.register(match_id, websocket, since)
    try:
        # 2. Query and enqueue retained balls after `since`.
        replay_balls = await get_match_balls_since(session_factory, match_id, since)
        for ball in replay_balls:
            ok = await hub.enqueue_replay(client, ball)
            if not ok:
                return

        # 3. Flush buffered live messages synchronously, dropping duplicates.
        hub.finish_replay(client)

        # 4. Stay connected until the client disconnects or the hub marks it stalled.
        while not client.closed:
            try:
                await websocket.receive_text()
            except WebSocketDisconnect:
                break
            except Exception:
                break
    finally:
        await hub.unregister(client)
