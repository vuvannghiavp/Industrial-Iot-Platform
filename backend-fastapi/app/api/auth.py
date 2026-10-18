from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.dependencies import CurrentUser, DbSession
from app.api.schemas import ChangePasswordRequest, RefreshRequest, TokenPair, UserRead
from app.core.security import create_token, decode_token, hash_password, verify_password
from app.models import User

router = APIRouter(prefix="/auth", tags=["authentication"])


def token_pair(user: User) -> TokenPair:
    return TokenPair(
        access_token=create_token(str(user.id), user.role, "access", user.token_version),
        refresh_token=create_token(str(user.id), user.role, "refresh", user.token_version),
    )


@router.post("/login", response_model=TokenPair)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession) -> TokenPair:
    # OAuth2 form uses `username`; clients submit their email in that field.
    user = db.query(User).filter(User.email == form.username).first()
    if user is None or not user.is_active or not verify_password(form.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")
    return token_pair(user)


@router.post("/refresh", response_model=TokenPair)
def refresh(request: RefreshRequest, db: DbSession) -> TokenPair:
    payload = decode_token(request.refresh_token, expected_type="refresh")
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active or payload.get("tv") != user.token_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive or unknown user")
    return token_pair(user)


@router.post("/change-password", response_model=TokenPair)
def change_password(
    payload: ChangePasswordRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> TokenPair:
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="New password must be different")
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")
    current_user.password_hash = hash_password(payload.new_password)
    # Reject every access and refresh token issued before this password change.
    current_user.token_version += 1
    db.commit()
    db.refresh(current_user)
    return token_pair(current_user)


@router.get("/me", response_model=UserRead)
def me(current_user: CurrentUser) -> User:
    return current_user
