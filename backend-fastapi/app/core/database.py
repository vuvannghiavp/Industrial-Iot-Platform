"""
Database layer.

SQLAlchemy 2.0 sync engine, session factory, and Base class.
Alembic migrations are the only supported way to create or change the schema.
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,        # auto-reconnect on lost connection
    pool_size=10,              # persistent connections in pool
    max_overflow=20,           # extra connections allowed temporarily
    pool_recycle=3600,         # recycle connections after 1 hour
    echo=settings.debug,       # log SQL in debug mode
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy models."""


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency: provides a DB session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
