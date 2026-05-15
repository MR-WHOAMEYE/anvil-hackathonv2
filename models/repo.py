"""
NEXUS — Repo ORM model.

Stores per-repository configuration: active status, auto-merge,
Slack webhook, scan frequency, detected languages.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Column, String, BigInteger, Boolean, DateTime, Text, ForeignKey, ARRAY,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from nexus.models.database import Base


class Repo(Base):
    __tablename__ = "repos"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    github_repo_id = Column(BigInteger, unique=True, nullable=False, index=True)
    full_name = Column(String(512), nullable=False)          # "owner/repo"
    default_branch = Column(String(128), default="main")
    is_active = Column(Boolean, default=True)
    auto_merge = Column(Boolean, default=False)               # Dangerous — explicit opt-in
    slack_webhook_url = Column(Text, nullable=True)
    scan_frequency = Column(String(32), default="daily")      # daily | on_push | on_issue
    languages = Column(ARRAY(Text), default=list)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))

    # Relationships
    user = relationship("User", back_populates="repos")
    jobs = relationship("Job", back_populates="repo", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<Repo {self.full_name} active={self.is_active}>"
