"""
User endpoints. The single administrator manages all user accounts.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from datetime import UTC, datetime
from sqlalchemy.orm import Session

from app.api.v1.dependencies import AdminUser, CurrentUser
from app.api.v1.deps import get_db
from app.core.security import hash_password
from app.models.entities import RefreshTokenSession, User
from app.schemas.user import UserCreate, UserOut, UserUpdate

router = APIRouter()


@router.get("/me", response_model=UserOut, tags=["users"])
def read_current_user(current_user: CurrentUser) -> UserOut:
    """Return the profile of the currently authenticated user."""
    return current_user


@router.get("", response_model=list[UserOut], tags=["users"])
def list_users(
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> list[UserOut]:
    """List accounts (admin only). Password hashes are never returned."""
    return db.query(User).order_by(User.created_at.desc()).all()


@router.get("/{user_id}", response_model=UserOut, tags=["users"])
def get_user(
    user_id: int,
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> UserOut:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED, tags=["users"])
def create_user(
    user_in: UserCreate,
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> UserOut:
    """Create a standard user account. The only admin cannot create another admin."""
    if db.query(User).filter(User.email == user_in.email).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

    user = User(
        email=user_in.email,
        password_hash=hash_password(user_in.password),
        role="user",
        is_active=True,
        token_version=0,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.patch("/{user_id}", response_model=UserOut, tags=["users"])
def update_user(
    user_id: int,
    user_in: UserUpdate,
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> UserOut:
    """Edit a standard user. Role changes are forbidden because there is one admin."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The administrator account cannot be changed through this endpoint",
        )
    if user_in.email is not None:
        duplicate = db.query(User).filter(User.email == user_in.email, User.id != user_id).first()
        if duplicate:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")
        user.email = user_in.email
    if user_in.password is not None:
        user.password_hash = hash_password(user_in.password)
        user.token_version += 1
    if user_in.is_active is not None:
        user.is_active = user_in.is_active
        user.token_version += 1
    if user_in.password is not None or user_in.is_active is not None:
        db.query(RefreshTokenSession).filter(RefreshTokenSession.user_id == user.id).update(
            {RefreshTokenSession.revoked_at: datetime.now(UTC)},
            synchronize_session=False,
        )
    db.commit()
    db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["users"])
def delete_user(
    user_id: int,
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> None:
    """Delete a standard user account. The single admin account is protected."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The single administrator account cannot be deleted",
        )
    db.delete(user)
    db.commit()
