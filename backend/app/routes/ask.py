from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select

from app.ask import ask_the_match
from app.commentary import get_recent_commentary
from app.cricket import TEAMS_BY_MATCH
from app.models import Ball

router = APIRouter(prefix="/api/matches", tags=["ai"])

MAX_QUESTION_LENGTH = 300


class AskRequest(BaseModel):
    question: str

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Question cannot be empty.")
        if len(cleaned) > MAX_QUESTION_LENGTH:
            raise ValueError(f"Question must be at most {MAX_QUESTION_LENGTH} characters.")
        return cleaned


def _ensure_match_exists(match_id: str) -> None:
    if match_id not in TEAMS_BY_MATCH:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )


def _client_rate_key(request: Request, match_id: str) -> str:
    # Guests can ask (SPEC section 8), so rate-limit by auth header hash or client IP.
    auth = request.headers.get("authorization", "")
    if auth:
        return f"ask:{match_id}:auth:{hash(auth)}"
    client_ip = request.client.host if request.client else "unknown"
    return f"ask:{match_id}:ip:{client_ip}"


@router.post("/{match_id}/ask")
async def ask_match(match_id: str, body: AskRequest, request: Request) -> dict:
    _ensure_match_exists(match_id)

    limiter = request.app.state.ask_rate_limiter
    if not limiter.allow(_client_rate_key(request, match_id)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded: please wait before asking another question.",
        )

    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        latest_cycle = await session.scalar(
            select(func.max(Ball.cycle)).where(Ball.match_id == match_id)
        )
        current_cycle = int(latest_cycle or 1)
        result = await session.execute(
            select(Ball)
            .where(Ball.match_id == match_id, Ball.cycle == current_cycle)
            .order_by(Ball.seq.asc())
        )
        cycle_balls = list(result.scalars().all())

    return await ask_the_match(
        question=body.question,
        match_id=match_id,
        cycle_balls=cycle_balls,
        llm_client=request.app.state.llm,
    )


@router.get("/{match_id}/commentary")
async def list_commentary(
    match_id: str,
    request: Request,
    limit: int = Query(default=180, ge=1, le=250),
) -> dict:
    _ensure_match_exists(match_id)
    items = await get_recent_commentary(request.app.state.session_factory, limit=limit)
    return {"commentary": items}
