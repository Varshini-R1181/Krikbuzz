from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.auth import require_admin
from app.cricket import TEAMS_BY_MATCH
from app.models import User
from app.simulator import get_match_balls_window, get_match_summary

router = APIRouter(prefix="/api/matches", tags=["matches"])


def _ensure_match_exists(match_id: str) -> None:
    if match_id not in TEAMS_BY_MATCH:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )


@router.get("")
async def list_matches(request: Request) -> dict:
    session_factory = request.app.state.session_factory
    matches = [
        await get_match_summary(session_factory, match_id)
        for match_id in TEAMS_BY_MATCH
    ]
    return {"matches": matches}


@router.get("/{match_id}/balls")
async def get_balls(match_id: str, request: Request, since: int = 0) -> dict:
    _ensure_match_exists(match_id)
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
    _ensure_match_exists(match_id)
    simulator = request.app.state.simulator
    return await simulator.step()
