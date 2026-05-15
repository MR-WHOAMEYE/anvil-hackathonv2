"""
NEXUS — JWT session management with Redis backing.

JWTs are signed with HS256, stored in Redis with TTL, and validated
on every authenticated request.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

import redis.asyncio as aioredis
from jose import jwt, JWTError
from fastapi import HTTPException, Security, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from nexus.config import get_settings
from nexus.models.database import get_db
from nexus.models.user import User

settings = get_settings()
security = HTTPBearer(auto_error=False)

JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 24
REDIS_SESSION_PREFIX = "nexus:session:"

# ── Redis connection ────────────────────────────────────────
_redis_client: Optional[aioredis.Redis] = None


async def get_redis() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_client


# ── JWT creation ────────────────────────────────────────────
def create_jwt(user_id: str) -> str:
    """Create a signed JWT with user_id as subject."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "iat": now,
        "exp": now + timedelta(hours=JWT_EXPIRATION_HOURS),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=JWT_ALGORITHM)


def decode_jwt(token: str) -> dict:
    """Decode and validate a JWT. Raises HTTPException on failure."""
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[JWT_ALGORITHM])
        if payload.get("exp") and datetime.fromtimestamp(payload["exp"], tz=timezone.utc) < datetime.now(timezone.utc):
            raise HTTPException(status_code=401, detail="Token expired")
        return payload
    except JWTError as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")


# ── Redis session store ─────────────────────────────────────
async def set_session(user_id: str, token: str) -> None:
    """Store JWT in Redis with TTL."""
    r = await get_redis()
    await r.setex(
        f"{REDIS_SESSION_PREFIX}{user_id}",
        timedelta(hours=JWT_EXPIRATION_HOURS),
        token,
    )


async def validate_session(user_id: str, token: str) -> bool:
    """Check that the JWT matches what's stored in Redis."""
    r = await get_redis()
    stored = await r.get(f"{REDIS_SESSION_PREFIX}{user_id}")
    return stored == token


async def invalidate_session(user_id: str) -> None:
    """Remove session from Redis (logout)."""
    r = await get_redis()
    await r.delete(f"{REDIS_SESSION_PREFIX}{user_id}")


# ── FastAPI dependency ──────────────────────────────────────
async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(security),
    db: Session = Depends(get_db),
) -> User:
    """
    Extract and validate JWT from Authorization header.
    Returns the authenticated User ORM instance.
    """
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication required")

    token = credentials.credentials
    payload = decode_jwt(token)
    user_id = payload.get("sub")

    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    # Validate against Redis session
    is_valid = await validate_session(user_id, token)
    if not is_valid:
        raise HTTPException(status_code=401, detail="Session expired or invalidated")

    # Fetch user from database
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    return user
