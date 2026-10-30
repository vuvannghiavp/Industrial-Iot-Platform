"""
User endpoints.

- GET /api/v1/users/me -> current authenticated user profile
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.v1.deps import get_current_user, get_db
from app.models.entities import User
from app.schemas.user import UserOut

router = APIRouter()


@router.get("/me", response_model=UserOut, tags=["users"])
def read_current_user(current_user: User = Depends(get_current_user)) -> UserOut:
    """Return the profile of the currently authenticated user."""
    return current_user