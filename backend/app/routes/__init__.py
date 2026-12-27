from fastapi import HTTPException, status

from app.cricket import TEAMS_BY_MATCH


def ensure_match_exists(match_id: str) -> None:
    if match_id not in TEAMS_BY_MATCH:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match '{match_id}' not found.",
        )
