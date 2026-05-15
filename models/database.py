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
    # Neon free tier allows ~10 simultaneous connections
    pool_size=5,
    max_overflow=5,
    pool_timeout=10,          # fail fast rather than hang
    pool_recycle=300,         # recycle connections every 5 min
    pool_pre_ping=False,      # skip ping overhead; use pool_recycle instead
    connect_args={
        "connect_timeout": 5,          # psycopg2 TCP timeout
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
