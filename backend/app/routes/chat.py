from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user, get_db
from app.cricket import TEAMS_BY_MATCH
from app.models import ChatMessage, User
from app.moderation import MAX_CHAT_LENGTH, moderate_chat_message

router = APIRouter(prefix="/api/matches", tags=["chat"])


class ChatRequest(BaseModel):
    text: str

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty.")
        if len(cleaned) > MAX_CHAT_LENGTH:
            raise ValueError(f"Message must be at most {MAX_CHAT_LENGTH} characters.")
        return cleaned


def _ensure_match_exists(match_id: str) -> None:
    if match_id not in TEAMS_BY_MATCH:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )


def _serialize_chat(msg: ChatMessage, user_name: str, include_type: bool = False) -> dict:
    # Never include "seq" or "type": "ball" on chat messages (SPEC section 5).
    payload = {
        "id": msg.id,
        "matchId": msg.match_id,
        "userId": msg.user_id,
        "userName": user_name,
        "text": msg.text,
        "createdAt": msg.created_at.isoformat() if msg.created_at is not None else None,
    }
    if include_type:
        payload["type"] = "chat"
    return payload


@router.get("/{match_id}/chat")
async def list_chat(
    match_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict:
    _ensure_match_exists(match_id)
    stmt = (
        select(ChatMessage, User.name)
        .join(User, User.id == ChatMessage.user_id)
        .where(ChatMessage.match_id == match_id)
        .order_by(ChatMessage.id.desc())
        .limit(limit)
    )
    rows = list((await db.execute(stmt)).all())
    rows.reverse()
    return {
        "messages": [_serialize_chat(msg, name) for msg, name in rows],
    }


@router.post("/{match_id}/chat", status_code=status.HTTP_201_CREATED)
async def post_chat(
    match_id: str,
    body: ChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    _ensure_match_exists(match_id)

    # Check rate limit BEFORE calling LLM moderation so floods can't burn LLM quota.
    limiter = request.app.state.chat_rate_limiter
    if not limiter.allow(f"{user.id}:{match_id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded: max 5 messages per 10 seconds.",
        )

    allowed, reason = await moderate_chat_message(body.text, request.app.state.llm)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=reason or "Message blocked by moderation.",
        )

    chat_msg = ChatMessage(match_id=match_id, user_id=user.id, text=body.text)
    db.add(chat_msg)
    await db.commit()
    await db.refresh(chat_msg)

    ws_payload = _serialize_chat(chat_msg, user.name, include_type=True)
    request.app.state.hub.broadcast(match_id, ws_payload)
    return ws_payload
