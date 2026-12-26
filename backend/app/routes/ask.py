import jwt
from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select

from app.ask import ask_the_match
from app.auth import decode_access_token
from app.commentary import get_recent_commentary
from app.cricket import TEAMS_BY_MATCH
from app.models import Ball, User
from app.summaries import list_innings_summaries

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


def _read_client_ip(request: Request) -> str:
    """Read client IP behind Render's reverse proxy (rightmost X-Forwarded-For entry)."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            return parts[-1]
    return request.client.host if request.client else "unknown"


async def _verified_user_id(request: Request) -> int | None:
    """Return verified user id from a valid Bearer JWT, else None (ignore unverified headers)."""
    auth = request.headers.get("authorization", "").strip()
    if not auth:
        return None
    scheme, _, token = auth.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    try:
        payload = decode_access_token(token.strip(), request.app.state.settings)
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        return None

    async with request.app.state.session_factory() as session:
        user = await session.get(User, user_id)
        return user.id if user is not None else None


async def _client_rate_key(request: Request, match_id: str) -> str:
    user_id = await _verified_user_id(request)
    if user_id is not None:
        return f"ask:{match_id}:user:{user_id}"
    return f"ask:{match_id}:ip:{_read_client_ip(request)}"


@router.post("/{match_id}/ask")
async def ask_match(match_id: str, body: AskRequest, request: Request) -> dict:
    _ensure_match_exists(match_id)

    limiter = request.app.state.ask_rate_limiter
    rate_key = await _client_rate_key(request, match_id)
    if not limiter.allow(rate_key):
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


@router.get("/{match_id}/summaries")
async def list_summaries(
    match_id: str,
    request: Request,
    limit: int = Query(default=24, ge=1, le=50),
) -> dict:
    _ensure_match_exists(match_id)
    items = await list_innings_summaries(
        request.app.state.session_factory, match_id, limit=limit
    )
    return {"summaries": items}
