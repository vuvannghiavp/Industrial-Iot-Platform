"""
Authentication endpoints.

- POST /api/v1/auth/login   -> email/password, returns JWT access token
- POST /api/v1/auth/register -> legacy admin-only user creation endpoint
"""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.api.v1.dependencies import AdminUser
from app.api.v1.deps import get_db
from app.core.security import create_token, hash_password, verify_password
from app.models.entities import User
from app.schemas.token import Token
from app.schemas.user import UserCreate, UserOut

router = APIRouter()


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
    access_token = create_token(
        subject=str(user.id),
        role=user.role,
        token_type="access",
        token_version=user.token_version,
    )
    return Token(access_token=access_token)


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
