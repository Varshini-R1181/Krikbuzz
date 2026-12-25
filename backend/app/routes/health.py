from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health() -> dict[str, str]:
    # Intentionally does not touch the database (SPEC section 4).
    return {"status": "ok"}
