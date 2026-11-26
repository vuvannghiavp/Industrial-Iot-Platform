"""
Authentication endpoints.

- POST /api/v1/auth/login   -> email/password, returns JWT access token
- POST /api/v1/auth/register -> legacy admin-only user creation endpoint
"""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from sqlalchemy import update

from app.api.v1.dependencies import AdminUser, CurrentUser
from app.api.v1.deps import get_db
from app.core.config import get_settings
from app.core.security import create_token, decode_token, hash_password, verify_password
from app.models.entities import RefreshTokenSession, User
from app.schemas.token import RefreshTokenRequest, Token
from app.schemas.user import ChangePasswordRequest, UserCreate, UserOut

router = APIRouter()


def issue_token_pair(user: User, db: Session) -> Token:
    """Create an access token and a persisted, one-time refresh-token session."""
    settings = get_settings()
    refresh_session = RefreshTokenSession(
        id=uuid4().hex,
        user_id=user.id,
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_days),
    )
    db.add(refresh_session)
    db.flush()
    return Token(
        access_token=create_token(
            subject=str(user.id),
            role=user.role,
            token_type="access",
            token_version=user.token_version,
        ),
        refresh_token=create_token(
            subject=str(user.id),
            role=user.role,
            token_type="refresh",
            token_version=user.token_version,
            expires_delta=timedelta(days=settings.refresh_token_days),
            session_id=refresh_session.id,
        ),
    )


@router.post("/login", response_model=Token, tags=["auth"])
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
) -> Token:
    """Authenticate with an OAuth2 password form; ``username`` is the user's email."""
    user = db.query(User).filter(User.email == form_data.username).first()
    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user"
        )
    tokens = issue_token_pair(user, db)
    db.commit()
    return tokens


@router.post("/refresh", response_model=Token, tags=["auth"])
def refresh_tokens(
    refresh_in: RefreshTokenRequest,
    db: Session = Depends(get_db),
) -> Token:
    """Rotate a refresh token and issue a new access/refresh token pair."""
    payload = decode_token(refresh_in.refresh_token, expected_type="refresh")
    session_id = payload.get("jti")
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token") from exc

    user = db.get(User, user_id)
    now = datetime.now(UTC)
    if (
        not isinstance(session_id, str)
        or user is None
        or not user.is_active
        or payload.get("tv") != user.token_version
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked refresh token")

    # Atomically consume the one-time session. Only one concurrent request can
    # change revoked_at from NULL and receive a replacement token pair.
    consumed_session = db.execute(
        update(RefreshTokenSession)
        .where(
            RefreshTokenSession.id == session_id,
            RefreshTokenSession.user_id == user.id,
            RefreshTokenSession.revoked_at.is_(None),
            RefreshTokenSession.expires_at > now,
        )
        .values(revoked_at=now)
        .returning(RefreshTokenSession.id)
    ).scalar_one_or_none()
    if consumed_session is None:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked refresh token")

    tokens = issue_token_pair(user, db)
    db.commit()
    return tokens


@router.post("/change-password", response_model=Token, tags=["auth"])
def change_password(
    password_in: ChangePasswordRequest,
    current_user: CurrentUser,
    db: Session = Depends(get_db),
) -> Token:
    """Change the current user's password and revoke every existing session."""
    if not verify_password(password_in.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    if verify_password(password_in.new_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must differ from the current password",
        )

    now = datetime.now(UTC)
    current_user.password_hash = hash_password(password_in.new_password)
    current_user.token_version += 1
    db.query(RefreshTokenSession).filter(
        RefreshTokenSession.user_id == current_user.id,
        RefreshTokenSession.revoked_at.is_(None),
    ).update(
        {RefreshTokenSession.revoked_at: now},
        synchronize_session=False,
    )
    tokens = issue_token_pair(current_user, db)
    db.commit()
    return tokens


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, tags=["auth"])
def logout(
    refresh_in: RefreshTokenRequest,
    db: Session = Depends(get_db),
) -> None:
    """Revoke the submitted refresh-token session without exposing session state."""
    payload = decode_token(refresh_in.refresh_token, expected_type="refresh")
    session_id = payload.get("jti")
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token") from exc

    session = db.get(RefreshTokenSession, session_id)
    if (
        not isinstance(session_id, str)
        or session is None
        or session.user_id != user_id
        or session.revoked_at is not None
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked refresh token")
    session.revoked_at = datetime.now(UTC)
    db.commit()


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED, tags=["auth"])
def register(
    user_in: UserCreate,
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> UserOut:
    """Create a standard user account (admin only; use ``POST /users`` for new clients)."""
    existing = db.query(User).filter(User.email == user_in.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )

    new_user = User(
        email=user_in.email,
        password_hash=hash_password(user_in.password),
        # Public registration must never grant administrative access.
        role="user",
        is_active=True,
        token_version=0,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user
