import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    create_access_token,
    get_current_user,
    get_db,
    get_settings,
    hash_password,
    verify_password,
)
from app.config import Settings
from app.google_auth import (
    GoogleTokenError,
    is_google_account,
    make_google_pw_sentinel,
    verify_google_id_token,
)
from app.models import User
from app.rate_limit import read_client_ip
from app.schemas import (
    AuthConfigResponse,
    AuthResponse,
    GoogleAuthRequest,
    LoginRequest,
    SignupRequest,
    UserOut,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    body: SignupRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    client_ip = read_client_ip(request.headers, request.client)
    signup_limiter = request.app.state.signup_rate_limiter
    if not signup_limiter.allow(f"signup:{client_ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many signup attempts. Please wait and try again.",
        )

    existing = await db.execute(select(User).where(User.email == body.email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email is already registered.",
        )

    # Signup can never set the role; every new account starts as a fan.
    user = User(
        email=body.email,
        pw_hash=hash_password(body.password),
        name=body.name,
        role="fan",
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email is already registered.",
        )
    await db.refresh(user)

    token = create_access_token(user, settings)
    return AuthResponse(token=token, user=UserOut.model_validate(user))


@router.post("/login", response_model=AuthResponse)
async def login(
    body: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    client_ip = read_client_ip(request.headers, request.client)
    ip_email_key = f"login_fail:{client_ip}:{body.email}"
    ip_key = f"login_fail_ip:{client_ip}"
    fail_limiter = request.app.state.login_fail_limiter
    fail_ip_limiter = request.app.state.login_fail_ip_limiter

    if fail_limiter.is_limited(ip_email_key) or fail_ip_limiter.is_limited(ip_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please wait and try again.",
        )

    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(body.password, user.pw_hash):
        fail_limiter.allow(ip_email_key)
        fail_ip_limiter.allow(ip_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(user, settings)
    return AuthResponse(token=token, user=UserOut.model_validate(user))


@router.get("/config", response_model=AuthConfigResponse)
async def auth_config(settings: Settings = Depends(get_settings)) -> AuthConfigResponse:
    return AuthConfigResponse(googleClientId=settings.google_client_id or None)


@router.post("/google", response_model=AuthResponse)
async def google_login(
    body: GoogleAuthRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google sign-in is not configured.",
        )

    client_ip = read_client_ip(request.headers, request.client)
    google_limiter = request.app.state.google_auth_rate_limiter
    if not google_limiter.allow(f"google_auth:{client_ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many Google sign-in attempts. Please wait and try again.",
        )

    try:
        verified = await asyncio.to_thread(
            verify_google_id_token, body.credential, settings.google_client_id
        )
    except GoogleTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        )

    sub = verified["sub"]
    email = verified["email"]
    name = verified["name"]
    sentinel = make_google_pw_sentinel(sub)

    result = await db.execute(select(User).where(User.email == email))
    existing = result.scalar_one_or_none()
    if existing is not None:
        if existing.pw_hash == sentinel:
            token = create_access_token(existing, settings)
            return AuthResponse(token=token, user=UserOut.model_validate(existing))
        if is_google_account(existing.pw_hash):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email is already linked to a different Google account.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please sign in with your password.",
        )

    by_sub = await db.execute(select(User).where(User.pw_hash == sentinel))
    existing_google = by_sub.scalar_one_or_none()
    if existing_google is not None:
        token = create_access_token(existing_google, settings)
        return AuthResponse(token=token, user=UserOut.model_validate(existing_google))

    # Every new Google account starts with role="fan" and cannot sign in with a password.
    user = User(
        email=email,
        pw_hash=sentinel,
        name=name,
        role="fan",
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please sign in with your password.",
        )
    await db.refresh(user)

    token = create_access_token(user, settings)
    return AuthResponse(token=token, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)
