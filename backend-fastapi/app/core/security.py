"""
Security utilities.

- Password hashing with Argon2 (via pwdlib)
- JWT access / refresh token creation & verification
"""

from datetime import UTC, datetime, timedelta
from typing import Any, Dict, Union

import jwt
from fastapi import HTTPException, status
from pwdlib import PasswordHash

from app.core.config import get_settings

password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """Hash a plain-text password using Argon2."""
    return password_hash.hash(password)


def verify_password(password: str, encoded_password: str) -> bool:
    """Verify a plain-text password against an Argon2 hash."""
    return password_hash.verify(password, encoded_password)


def create_token(
    subject: str,
    role: str,
    token_type: str,
    token_version: int,
    expires_delta: timedelta | None = None,
    session_id: str | None = None,
) -> str:
    """
    Create a signed JWT token.

    Args:
        subject: user identifier (usually email or user id)
        role: user role (admin, user, ...)
        token_type: "access" or "refresh"
        token_version: current token version for revocation support
        expires_delta: custom expiration; if None, uses settings default
    """
    settings = get_settings()
    if expires_delta:
        lifespan = expires_delta
    else:
        lifespan = (
            timedelta(minutes=settings.access_token_minutes)
            if token_type == "access"
            else timedelta(days=settings.refresh_token_days)
        )
    now = datetime.now(UTC)
    to_encode: Dict[str, Any] = {
        "sub": subject,
        "role": role,
        "type": token_type,
        "tv": token_version,
        "iat": now,
        "exp": now + lifespan,
    }
    if session_id is not None:
        to_encode["jti"] = session_id
    return jwt.encode(
        to_encode, settings.jwt_secret, algorithm=settings.jwt_algorithm
    )


def decode_token(token: str, expected_type: str = "access") -> Dict[str, Any]:
    """
    Decode and verify a JWT token.

    Returns the payload dict if valid.
    Raises HTTPException 401 if invalid or expired.
    """
    try:
        payload = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=[get_settings().jwt_algorithm],
        )
        if payload.get("type") != expected_type or not payload.get("sub"):
            raise ValueError("Wrong token type")
        return payload
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        ) from exc
