from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user, get_db
from app.cricket import MAX_OVERS, TEAMS_BY_MATCH
from app.models import Prediction, User
from app.predictions import (
    acquire_prediction_lock,
    classify_window_mismatch,
    get_leaderboard,
    get_open_prediction_window,
    load_current_cycle_balls,
)

router = APIRouter(prefix="/api/matches", tags=["predictions"])


class PredictionRequest(BaseModel):
    innings: int = Field(ge=1, le=2)
    over: int = Field(ge=1, le=MAX_OVERS)
    bucket: Literal["0-5", "6-10", "11+"]


def _ensure_match_exists(match_id: str) -> None:
    if match_id not in TEAMS_BY_MATCH:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )


@router.post("/{match_id}/predictions", status_code=status.HTTP_201_CREATED)
async def create_prediction(
    match_id: str,
    body: PredictionRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    _ensure_match_exists(match_id)

    # Share the simulator's delivery lock so window check and insert are atomic
    # with the first delivery locking that over.
    simulator = request.app.state.simulator
    async with simulator.lock:
        await acquire_prediction_lock(db, simulator._pg_lock_key)
        current_cycle, cycle_balls = await load_current_cycle_balls(db, match_id)
        window = get_open_prediction_window(cycle_balls, current_cycle, match_id)

        if body.innings != window.innings or body.over != window.over:
            started_keys = {(b.innings, b.over) for b in cycle_balls if b.cycle == current_cycle}
            code, detail = classify_window_mismatch(body.innings, body.over, window, started_keys)
            raise HTTPException(status_code=code, detail=detail)

        prediction = Prediction(
            user_id=user.id,
            match_id=match_id,
            cycle=window.cycle,
            innings=body.innings,
            over=body.over,
            bucket=body.bucket,
            points=None,
        )
        db.add(prediction)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="You have already submitted a prediction for this over.",
            )
        await db.refresh(prediction)

    return {
        "id": prediction.id,
        "matchId": prediction.match_id,
        "cycle": prediction.cycle,
        "innings": prediction.innings,
        "over": prediction.over,
        "bucket": prediction.bucket,
        "points": prediction.points,
    }


@router.get("/{match_id}/leaderboard")
async def leaderboard(
    match_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    _ensure_match_exists(match_id)

    current_cycle, cycle_balls = await load_current_cycle_balls(db, match_id)
    window = get_open_prediction_window(cycle_balls, current_cycle, match_id)
    rows = await get_leaderboard(db, match_id)

    return {
        "leaderboard": rows,
        "openWindow": {
            "cycle": window.cycle,
            "innings": window.innings,
            "over": window.over,
        },
    }
