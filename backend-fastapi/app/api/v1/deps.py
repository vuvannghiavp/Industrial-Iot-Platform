"""Compatibility exports for the canonical v1 dependency module."""

from app.api.v1.dependencies import get_current_user
from app.core.database import get_db

__all__ = ["get_current_user", "get_db"]
