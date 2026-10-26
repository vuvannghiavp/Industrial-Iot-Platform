"""
Pydantic schemas for Authentication tokens.
"""

from pydantic import BaseModel


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TokenPayload(BaseModel):
    sub: str | None = None
    role: str | None = None
    token_type: str | None = None
    tv: int | None = None