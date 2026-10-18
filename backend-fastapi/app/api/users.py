from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.api.dependencies import AdminUser, DbSession
from app.api.schemas import UserCreate, UserRead, UserUpdate
from app.core.security import hash_password
from app.models import User

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserRead])
def list_users(_admin: AdminUser, db: DbSession) -> list[User]:
    return db.query(User).order_by(User.created_at.desc()).all()


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def create_user(payload: UserCreate, _admin: AdminUser, db: DbSession) -> User:
    # Email is treated as an exact account identifier in this deployment.
    # The operator must enter the same casing at login that the admin used
    # when creating the account.
    email = str(payload.email)
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already exists")
    user = User(email=email, password_hash=hash_password(payload.password), role=payload.role)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.patch("/{user_id}", response_model=UserRead)
def update_user(user_id: int, payload: UserUpdate, admin: AdminUser, db: DbSession) -> User:
    if payload.role is None and payload.is_active is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Provide role or is_active")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    removes_admin_access = user.role == "admin" and user.is_active and (
        payload.role == "user" or payload.is_active is False
    )
    if removes_admin_access:
        active_admin_count = db.scalar(
            select(func.count(User.id)).where(User.role == "admin", User.is_active.is_(True))
        ) or 0
        if active_admin_count <= 1:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="At least one active admin is required")
        if user.id == admin.id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An admin cannot remove their own admin access")

    changed = False
    if payload.role is not None and payload.role != user.role:
        user.role = payload.role
        changed = True
    if payload.is_active is not None and payload.is_active != user.is_active:
        user.is_active = payload.is_active
        changed = True
    if changed:
        # A role/status change immediately invalidates the user's prior tokens.
        user.token_version += 1
        db.commit()
        db.refresh(user)
    return user
