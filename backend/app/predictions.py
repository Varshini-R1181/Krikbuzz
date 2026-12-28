"""Over-run predictions, lock window checks, idempotent scoring, and leaderboard (SPEC section 6)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.cricket import MAX_LEGAL_BALLS, MAX_OVERS, MAX_WICKETS, ball_total_runs
from app.cycle_cache import CurrentCycleCache
from app.models import Ball, Prediction, User
from app.simulator import derive_next_state

BUCKETS: tuple[str, ...] = ("0-5", "6-10", "11+")


async def acquire_prediction_lock(session: AsyncSession, lock_key: int) -> None:
    """Share the simulator's transaction-scoped match lock on PostgreSQL."""
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:lock_key)"),
            {"lock_key": lock_key},
        )


@dataclass(frozen=True)
class PredictionWindow:
    cycle: int
    innings: int
    over: int


def runs_to_bucket(runs: int) -> str:
    if runs <= 5:
        return "0-5"
    if runs <= 10:
        return "6-10"
    return "11+"


def calculate_points(predicted_bucket: str, actual_bucket: str) -> int:
    if predicted_bucket == actual_bucket:
        return 10
    if abs(BUCKETS.index(predicted_bucket) - BUCKETS.index(actual_bucket)) == 1:
        return 3
    return 0


def get_open_prediction_window(
    cycle_balls: list[Ball],
    current_cycle: int,
    match_id: str,
) -> PredictionWindow:
    """Return the single (cycle, innings, over) currently open for predictions.

    Rules (SPEC section 6):
    - Overs are numbered from 1.
    - Only the next over is open; it locks at its first delivery (legal or not).
    - For over 1 of an innings, it opens during the last over before it (or innings break).
    """
    state = derive_next_state(cycle_balls, current_cycle, match_id)

    # Check if any delivery (legal or illegal) has started for (state.innings, state.over).
    started_keys = {
        (b.innings, b.over) for b in cycle_balls if b.cycle == state.cycle
    }
    if (state.innings, state.over) not in started_keys:
        return PredictionWindow(cycle=state.cycle, innings=state.innings, over=state.over)

    # Current over has already started (locked), so open the next over.
    if state.over < MAX_OVERS:
        return PredictionWindow(cycle=state.cycle, innings=state.innings, over=state.over + 1)

    # We are in the final over (over 20) of the current innings -> open over 1 of the next.
    if state.innings == 1:
        return PredictionWindow(cycle=state.cycle, innings=2, over=1)
    return PredictionWindow(cycle=state.cycle + 1, innings=1, over=1)


def classify_window_mismatch(
    requested_innings: int,
    requested_over: int,
    window: PredictionWindow,
    started_keys: set[tuple[int, int]],
) -> tuple[int, str]:
    """Return (http_status, detail) when a prediction does not match the open window."""
    if (requested_innings, requested_over) in started_keys:
        return 409, f"Predictions for innings {requested_innings}, over {requested_over} are locked."

    if requested_innings < window.innings and window.innings == 2:
        return 409, f"Innings {requested_innings}, over {requested_over} has already passed."

    if requested_innings == window.innings and requested_over < window.over:
        return 409, f"Predictions for innings {requested_innings}, over {requested_over} are locked."

    # If the previous innings already ended and we rolled over to cycle+1, inn 1 over 1,
    # any request for inn 2 of the finished cycle is past.
    if window.innings == 1 and window.over == 1 and requested_innings == 2:
        return 409, f"Innings {requested_innings}, over {requested_over} has already passed."

    return (
        422,
        f"Predictions are only open for innings {window.innings}, over {window.over}.",
    )


async def load_current_cycle_balls(
    session: AsyncSession,
    match_id: str,
    cycle_cache: CurrentCycleCache | None = None,
) -> tuple[int, list[Ball]]:
    if cycle_cache is not None:
        return await cycle_cache.load(match_id, session=session)
    latest_cycle = await session.scalar(
        select(func.max(Ball.cycle)).where(Ball.match_id == match_id)
    )
    current_cycle = int(latest_cycle or 1)
    result = await session.execute(
        select(Ball)
        .where(Ball.match_id == match_id, Ball.cycle == current_cycle)
        .order_by(Ball.seq.asc())
    )
    return current_cycle, list(result.scalars().all())


async def score_completed_overs(
    session: AsyncSession,
    match_id: str,
    cycle: int,
    cycle_balls: list[Ball] | None = None,
) -> int:
    """Idempotently score all unscored predictions for completed overs in `cycle`.

    An over is complete once it has 6 legal balls, or when its innings ends early
    (all-out at 10 wickets, 20 overs, or target passed in innings 2).
    When `cycle_balls` is supplied by the simulator, skips re-querying `balls`.
    """
    if cycle_balls is None:
        result = await session.execute(
            select(Ball)
            .where(Ball.match_id == match_id, Ball.cycle == cycle)
            .order_by(Ball.seq.asc())
        )
        cycle_balls = list(result.scalars().all())
    if not cycle_balls:
        return 0

    inn1_balls = [b for b in cycle_balls if b.innings == 1]
    inn2_balls = [b for b in cycle_balls if b.innings == 2]

    inn1_runs = sum(ball_total_runs(b) for b in inn1_balls)
    inn1_wickets = sum(1 for b in inn1_balls if b.wicket_type is not None)
    inn1_legal = sum(1 for b in inn1_balls if b.legal)
    inn1_complete = inn1_wickets >= MAX_WICKETS or inn1_legal >= MAX_LEGAL_BALLS

    inn2_complete = False
    if inn1_complete and inn2_balls:
        target = inn1_runs + 1
        inn2_runs = sum(ball_total_runs(b) for b in inn2_balls)
        inn2_wickets = sum(1 for b in inn2_balls if b.wicket_type is not None)
        inn2_legal = sum(1 for b in inn2_balls if b.legal)
        inn2_complete = (
            inn2_wickets >= MAX_WICKETS
            or inn2_legal >= MAX_LEGAL_BALLS
            or inn2_runs >= target
        )

    runs_by_over: dict[tuple[int, int], int] = defaultdict(int)
    legal_by_over: dict[tuple[int, int], int] = defaultdict(int)
    for ball in cycle_balls:
        key = (ball.innings, ball.over)
        runs_by_over[key] += ball_total_runs(ball)
        if ball.legal:
            legal_by_over[key] += 1

    completed_overs: set[tuple[int, int]] = set()
    for key in runs_by_over:
        innings_num = key[0]
        if (
            legal_by_over[key] >= 6
            or (innings_num == 1 and inn1_complete)
            or (innings_num == 2 and inn2_complete)
        ):
            completed_overs.add(key)

    if not completed_overs:
        return 0

    preds_result = await session.execute(
        select(Prediction).where(
            Prediction.match_id == match_id,
            Prediction.cycle == cycle,
            Prediction.points.is_(None),
        )
    )
    unscored = list(preds_result.scalars().all())

    scored_count = 0
    for pred in unscored:
        key = (pred.innings, pred.over)
        if key not in completed_overs:
            continue
        actual_bucket = runs_to_bucket(runs_by_over[key])
        pred.points = calculate_points(pred.bucket, actual_bucket)
        scored_count += 1

    return scored_count


async def get_leaderboard(session: AsyncSession, match_id: str) -> list[dict[str, Any]]:
    """Aggregate prediction points across all cycles for `match_id`, highest first."""
    stmt = (
        select(
            User.id,
            User.name,
            func.coalesce(func.sum(Prediction.points), 0).label("points"),
            func.count(Prediction.id).label("predictions"),
            func.count(Prediction.points).label("scored"),
        )
        .join(Prediction, Prediction.user_id == User.id)
        .where(Prediction.match_id == match_id)
        .group_by(User.id, User.name)
        .order_by(
            func.coalesce(func.sum(Prediction.points), 0).desc(),
            func.count(Prediction.id).asc(),
            User.name.asc(),
        )
    )
    rows = (await session.execute(stmt)).all()
    return [
        {
            "rank": idx,
            "userId": row.id,
            "name": row.name,
            "points": int(row.points),
            "predictions": int(row.predictions),
            "scored": int(row.scored),
        }
        for idx, row in enumerate(rows, start=1)
    ]
