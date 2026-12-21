from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import (
    clear_login_failures,
    create_access_token,
    decode_jwt_token,
    get_current_user,
    get_refresh_cookie,
    hash_password,
    is_login_locked_out,
    issue_refresh_token,
    record_login_failure,
    revoke_refresh_token,
    rotate_refresh_token,
    verify_password,
)
from app.models.db_models import User
from app.models.schemas import LoginRequest, RegisterRequest, TokenResponse, UserResponse

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _set_refresh_cookie(response: Response, refresh_token: str, max_age: int) -> None:
    settings = get_settings()
    response.set_cookie(
        key="maoc_refresh",
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=max_age,
        path="/api/v1/auth",
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Register a new customer/operator account (least-privilege viewer role by default)."""
    email_norm = body.email.lower().strip()
    if "@" not in email_norm or "." not in email_norm.split("@")[-1]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Please provide a valid email address",
        )

    existing = (
        await db.execute(select(User).where(User.email == email_norm))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        email=email_norm,
        password_hash=hash_password(body.password),
        role="viewer",
        is_active=True,
    )
    db.add(user)
    await db.flush()

    client_ip = request.client.host if request.client else "unknown"
    access_token, expires_in = create_access_token(user_id=str(user.id), role=user.role)
    refresh_token, refresh_ttl = await issue_refresh_token(user_id=str(user.id), role=user.role)
    _set_refresh_cookie(response, refresh_token, refresh_ttl)

    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="auth.register",
        payload={"user_id": str(user.id), "role": user.role, "ip": client_ip},
    )
    await db.commit()
    await db.refresh(user)

    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    client_ip = request.client.host if request.client else "unknown"
    email_norm = body.email.lower().strip()

    if await is_login_locked_out(client_ip, email_norm):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Account temporarily locked for 15 minutes.",
        )

    user = (
        await db.execute(select(User).where(User.email == email_norm, User.is_active.is_(True)))
    ).scalar_one_or_none()

    if user is None or not verify_password(body.password, user.password_hash):
        _, locked = await record_login_failure(db, client_ip, email_norm)
        await db.commit()
        if locked:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Account temporarily locked after 5 failed login attempts.",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    await clear_login_failures(client_ip, email_norm)
    access_token, expires_in = create_access_token(user_id=str(user.id), role=user.role)
    refresh_token, refresh_ttl = await issue_refresh_token(user_id=str(user.id), role=user.role)
    _set_refresh_cookie(response, refresh_token, refresh_ttl)

    await record_audit_event(
        db,
        actor=f"user:{user.email}",
        event_type="auth.login_success",
        payload={"user_id": str(user.id), "role": user.role, "ip": client_ip},
    )
    await db.commit()

    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserResponse.model_validate(user),
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    response: Response,
    refresh_cookie: str | None = Depends(get_refresh_cookie),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    if not refresh_cookie:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing refresh cookie")

    new_access, new_refresh, refresh_ttl, _ = await rotate_refresh_token(refresh_cookie)
    payload = decode_jwt_token(new_access)
    user = (
        await db.execute(select(User).where(User.id == UUID(payload["sub"]), User.is_active.is_(True)))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive")

    _set_refresh_cookie(response, new_refresh, refresh_ttl)
    settings = get_settings()
    return TokenResponse(
        access_token=new_access,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
        user=UserResponse.model_validate(user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    refresh_cookie: str | None = Depends(get_refresh_cookie),
) -> None:
    await revoke_refresh_token(refresh_cookie)
    response.delete_cookie(key="maoc_refresh", path="/api/v1/auth")


@router.get("/me", response_model=UserResponse)
async def get_me(user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(user)
