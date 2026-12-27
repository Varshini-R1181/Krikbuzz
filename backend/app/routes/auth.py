import asyncio
import hashlib
import logging
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete, select, update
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
from app.mailer import MailDeliveryError
from app.google_auth import (
    GoogleTokenError,
    is_google_account,
    make_google_pw_sentinel,
    verify_google_id_token,
)
from app.models import PasswordResetToken, User
from app.rate_limit import read_client_ip
from app.schemas import (
    AuthConfigResponse,
    AuthResponse,
    GoogleAuthRequest,
    LoginRequest,
    MessageResponse,
    PasswordResetConfirm,
    PasswordResetRequest,
    SignupRequest,
    UserOut,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)

RESET_REQUESTED_MESSAGE = (
    "If an account exists for that email, password reset instructions will be sent."
)
RESET_UNAVAILABLE_MESSAGE = "Password reset email is temporarily unavailable."
INVALID_RESET_TOKEN_MESSAGE = "Invalid or expired password reset token."
EMAIL_ALREADY_REGISTERED_MESSAGE = "Email is already registered."
GOOGLE_PASSWORD_EXISTS_MESSAGE = (
    "An account with this email already exists. Please sign in with your password."
)
RESET_TOKEN_TTL_SECONDS = 30 * 60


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
            detail=EMAIL_ALREADY_REGISTERED_MESSAGE,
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
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=EMAIL_ALREADY_REGISTERED_MESSAGE,
        ) from exc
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


@router.post(
    "/password-reset/request",
    response_model=MessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_password_reset(
    body: PasswordResetRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    client_ip = read_client_ip(request.headers, request.client)
    request_ip_limiter = request.app.state.password_reset_request_ip_limiter
    request_email_limiter = request.app.state.password_reset_request_email_limiter
    if not request_ip_limiter.allow(f"password_reset_request:{client_ip}") or not (
        request_email_limiter.allow(f"password_reset_email:{body.email}")
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password reset requests. Please wait and try again.",
        )

    mailer = request.app.state.password_reset_mailer
    if not mailer.configured:
        issues = getattr(mailer, "configuration_issues", None)
        if issues:
            logger.warning(
                "Password reset mail unavailable: missing/invalid %s",
                ", ".join(issues),
            )
        else:
            logger.warning("Password reset mail unavailable: mailer is not configured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=RESET_UNAVAILABLE_MESSAGE,
        )

    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()
    if user is None:
        return MessageResponse(message=RESET_REQUESTED_MESSAGE)

    now = int(time.time())
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    await db.execute(
        delete(PasswordResetToken).where(
            (PasswordResetToken.user_id == user.id)
            | (PasswordResetToken.expires_at <= now)
        )
    )
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=token_hash,
            expires_at=now + RESET_TOKEN_TTL_SECONDS,
        )
    )
    await db.commit()

    try:
        await asyncio.to_thread(mailer.send_password_reset, user.email, token)
    except MailDeliveryError as exc:
        await db.execute(
            delete(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
        )
        await db.commit()
        logger.warning("Password reset mail delivery failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=RESET_UNAVAILABLE_MESSAGE,
        ) from exc

    return MessageResponse(message=RESET_REQUESTED_MESSAGE)


@router.post(
    "/password-reset/confirm",
    response_model=MessageResponse,
)
async def confirm_password_reset(
    body: PasswordResetConfirm,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    client_ip = read_client_ip(request.headers, request.client)
    limiter = request.app.state.password_reset_confirm_ip_limiter
    if not limiter.allow(f"password_reset_confirm:{client_ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password reset attempts. Please wait and try again.",
        )

    token_hash = hashlib.sha256(body.token.encode("utf-8")).hexdigest()
    result = await db.execute(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
    )
    reset_token = result.scalar_one_or_none()
    now = int(time.time())
    if (
        reset_token is None
        or reset_token.used_at is not None
        or reset_token.expires_at <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_RESET_TOKEN_MESSAGE,
        )

    claimed = await db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.id == reset_token.id,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .values(used_at=now)
    )
    if claimed.rowcount != 1:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_RESET_TOKEN_MESSAGE,
        )

    user_result = await db.execute(select(User).where(User.id == reset_token.user_id))
    user = user_result.scalar_one_or_none()
    if user is None:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_RESET_TOKEN_MESSAGE,
        )

    user.pw_hash = hash_password(body.new_password)
    await db.commit()
    return MessageResponse(message="Password updated.")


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
        ) from exc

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
            detail=GOOGLE_PASSWORD_EXISTS_MESSAGE,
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
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=GOOGLE_PASSWORD_EXISTS_MESSAGE,
        ) from exc
    await db.refresh(user)

    token = create_access_token(user, settings)
    return AuthResponse(token=token, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)
