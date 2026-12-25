from fastapi import APIRouter, Response

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health() -> dict[str, str]:
    # Intentionally does not touch the database (SPEC section 4).
    return {"status": "ok"}


@router.head("/api/health")
async def health_head() -> Response:
    # Intentionally does not touch the database (SPEC section 4).
    return Response(status_code=200)
