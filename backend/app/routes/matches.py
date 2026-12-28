from fastapi import APIRouter, Depends, Request

from app.auth import require_admin
from app.cricket import TEAMS_BY_MATCH
from app.models import User
from app.routes import ensure_match_exists
from app.simulator import get_match_balls_window, get_match_summary

router = APIRouter(prefix="/api/matches", tags=["matches"])


@router.get("")
async def list_matches(request: Request) -> dict:
    session_factory = request.app.state.session_factory
    cycle_cache = request.app.state.cycle_cache
    matches = [
        await get_match_summary(session_factory, match_id, cycle_cache=cycle_cache)
        for match_id in TEAMS_BY_MATCH
    ]
    return {"matches": matches}


@router.get("/{match_id}/balls")
async def get_balls(match_id: str, request: Request, since: int = 0) -> dict:
    ensure_match_exists(match_id)
    balls, min_retained_seq, truncated = await get_match_balls_window(
        request.app.state.session_factory,
        match_id,
        since,
    )
    return {
        "balls": balls,
        "minRetainedSeq": min_retained_seq,
        "truncated": truncated,
    }


@router.post("/{match_id}/simulate")
async def simulate_match(
    match_id: str,
    request: Request,
    _: User = Depends(require_admin),
) -> dict:
    ensure_match_exists(match_id)
    simulator = request.app.state.simulator
    return await simulator.step()
