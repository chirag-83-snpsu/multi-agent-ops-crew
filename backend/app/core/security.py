import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.db import get_db
from app.core.redis_client import get_redis
from app.models.db_models import ApiKey, User

_ph = PasswordHasher()
_bearer_scheme = HTTPBearer(auto_error=False)

ROLE_RANK: dict[str, int] = {
    "viewer": 1,
    "operator": 2,
    "admin": 3,
}


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def create_access_token(*, user_id: str, role: str) -> tuple[str, int]:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    ttl_seconds = settings.jwt_access_token_expire_minutes * 60
    payload = {
        "sub": user_id,
        "role": role,
        "type": "access",
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_current_secret, algorithm=settings.jwt_algorithm)
    return token, ttl_seconds


def decode_jwt_token(token: str) -> dict[str, Any]:
    """Decode JWT supporting zero-downtime dual-key rotation (CURRENT + PREVIOUS)."""
    settings = get_settings()
    secrets_to_try = [settings.jwt_current_secret]
    if settings.jwt_previous_secret:
        secrets_to_try.append(settings.jwt_previous_secret)

    last_exc: Exception | None = None
    for secret in secrets_to_try:
        try:
            return jwt.decode(token, secret, algorithms=[settings.jwt_algorithm])
        except jwt.InvalidTokenError as exc:
            last_exc = exc
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=f"Invalid or expired token: {last_exc}",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def issue_refresh_token(user_id: str, role: str) -> tuple[str, int]:
    settings = get_settings()
    jti = secrets.token_urlsafe(32)
    ttl_seconds = settings.jwt_refresh_token_expire_days * 86400
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "role": role,
        "type": "refresh",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_current_secret, algorithm=settings.jwt_algorithm)
    redis = get_redis()
    await redis.set(f"refresh:{jti}", user_id, ex=ttl_seconds)
    return token, ttl_seconds


async def rotate_refresh_token(refresh_token: str) -> tuple[str, str, int, User | None]:
    payload = decode_jwt_token(refresh_token)
    if payload.get("type") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token type")

    jti = payload.get("jti", "")
    user_id = payload.get("sub", "")
    role = payload.get("role", "viewer")

    redis = get_redis()
    stored_user = await redis.getdel(f"refresh:{jti}")
    if not stored_user or stored_user != user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token revoked or already rotated",
        )

    new_access, _ = create_access_token(user_id=user_id, role=role)
    new_refresh, refresh_ttl = await issue_refresh_token(user_id=user_id, role=role)
    return new_access, new_refresh, refresh_ttl, None


async def revoke_refresh_token(refresh_token: str | None) -> None:
    if not refresh_token:
        return
    try:
        payload = decode_jwt_token(refresh_token)
        jti = payload.get("jti")
        if jti:
            await get_redis().delete(f"refresh:{jti}")
    except HTTPException:
        pass


async def is_login_locked_out(client_ip: str, email: str) -> bool:
    settings = get_settings()
    redis = get_redis()
    key = f"login_fail:{client_ip}:{email.lower()}"
    raw = await redis.get(key)
    return raw is not None and int(raw) >= settings.login_max_attempts


async def record_login_failure(
    db: AsyncSession, client_ip: str, email: str
) -> tuple[int, bool]:
    settings = get_settings()
    redis = get_redis()
    key = f"login_fail:{client_ip}:{email.lower()}"
    attempts = await redis.incr(key)
    await redis.expire(key, settings.login_lockout_seconds)
    locked = attempts >= settings.login_max_attempts

    await record_audit_event(
        db,
        actor=f"email:{email.lower()}",
        event_type="auth.lockout" if locked else "auth.login_failed",
        payload={"ip": client_ip, "attempts": attempts, "locked": locked},
    )
    return attempts, locked


async def clear_login_failures(client_ip: str, email: str) -> None:
    await get_redis().delete(f"login_fail:{client_ip}:{email.lower()}")


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    db: AsyncSession = Depends(get_db),
) -> User:
    # Optional service API key path (maoc_live_...)
    if credentials is None and x_api_key:
        key_hash = hashlib.sha256(x_api_key.encode("utf-8")).hexdigest()
        res = await db.execute(
            select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_active.is_(True))
        )
        api_key = res.scalar_one_or_none()
        if api_key is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
        return User(
            id=api_key.id,
            email=f"service:{api_key.name}",
            password_hash="",
            role=api_key.role,
            is_active=True,
        )

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_jwt_token(credentials.credentials)
    if payload.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid access token")

    try:
        user_id = uuid.UUID(payload["sub"])
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject") from exc

    res = await db.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))
    user = res.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    return user


def require_role(min_role: str):
    """FastAPI dependency enforcing minimum RBAC role: viewer < operator < admin."""
    min_rank = ROLE_RANK[min_role]

    async def _dependency(user: User = Depends(get_current_user)) -> User:
        user_rank = ROLE_RANK.get(user.role, 0)
        if user_rank < min_rank:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' lacks required '{min_role}' permission",
            )
        return user

    return _dependency


def get_refresh_cookie(refresh_token: str | None = Cookie(default=None, alias="maoc_refresh")) -> str | None:
    return refresh_token
