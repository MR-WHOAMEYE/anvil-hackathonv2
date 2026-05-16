"""
NEXUS — CloneReport ORM model.

Stores the result of an automated repo clone + analysis run.
Every job trigger (manual or webhook) creates one CloneReport,
linked to the originating Job.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, String, Text, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from nexus.models.database import Base


class CloneReport(Base):
    __tablename__ = "clone_reports"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(as_uuid=True), ForeignKey("jobs.id"), nullable=False, index=True)
    repo_id = Column(UUID(as_uuid=True), ForeignKey("repos.id"), nullable=False, index=True)

    # How the parent job was triggered
    trigger = Column(String(64), nullable=False, default="manual")  # manual | webhook

    # Git info captured at clone time
    commit_sha = Column(String(64), nullable=True)
    branch = Column(String(256), nullable=True)

    # Status lifecycle: pending → cloning → analyzing → done | failed
    status = Column(String(64), nullable=False, default="pending", index=True)

    # Full structured analysis (JSONB)
    report = Column(JSONB, nullable=True)

    # Full markdown report text
    report_md = Column(Text, nullable=True)

    error_message = Column(Text, nullable=True)

    created_at = Column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    job = relationship("Job", back_populates="clone_report")
    repo = relationship("Repo")

    def __repr__(self) -> str:
        return f"<CloneReport job={self.job_id} status={self.status}>"
