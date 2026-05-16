"""
NEXUS — Database engine, session factory, and Base declarative class.

Every module imports ``SessionLocal`` or ``get_db`` from here.
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from nexus.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    # Increased pool size for concurrent job processing
    pool_size=10,
    max_overflow=10,
    pool_timeout=30,          # increased timeout to prevent exhaustion errors
    pool_recycle=300,         # recycle connections every 5 min
    pool_pre_ping=True,       # ping connections to detect stale ones
    connect_args={
        "connect_timeout": 10,         # increased TCP timeout
    },
    echo=False,
)

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""
    pass


def get_db():
    """FastAPI dependency — yields a scoped session, auto-closes."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
