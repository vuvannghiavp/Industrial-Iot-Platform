"""
Authentication endpoints.

- POST /api/v1/auth/login   -> email/password, returns JWT access token
- POST /api/v1/auth/register -> create new user account
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.v1.deps import get_db
from app.core.security import create_token, decode_token, hash_password, verify_password
from app.models.entities import User
from app.schemas.token import Token
from app.schemas.user import UserCreate, UserOut

router = APIRouter()


@router.post("/login", response_model=Token, tags=["auth"])
def login(email: str, password: str, db: Session = Depends(get_db)) -> Token:
    """Authenticate user and return JWT access token."""
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(password, user.password_hash):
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
def register(user_in: UserCreate, db: Session = Depends(get_db)) -> UserOut:
    """Create a new user account."""
    existing = db.query(User).filter(User.email == user_in.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )

    new_user = User(
        email=user_in.email,
        password_hash=hash_password(user_in.password),
        role=user_in.role,
        is_active=True,
        token_version=0,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user