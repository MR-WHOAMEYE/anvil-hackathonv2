"""
NEXUS — Job, SandboxRun, and FixPattern ORM models.

Jobs track the full lifecycle: pending → investigating → sandboxing →
pr_opened → merged | failed | escalated.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Column, String, Boolean, Integer, Float, DateTime, Text, ForeignKey,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from nexus.models.database import Base


class Job(Base):
    __tablename__ = "jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repo_id = Column(UUID(as_uuid=True), ForeignKey("repos.id"), nullable=False, index=True)
    job_type = Column(String(64), nullable=False)           # bug_fix | security | dependency | optimization
    trigger = Column(String(64), nullable=False)            # scheduled | webhook | manual | issue
    status = Column(String(64), default="pending", index=True)
    confidence = Column(Float, nullable=True)
    hypothesis = Column(Text, nullable=True)
    fix_branch = Column(String(256), nullable=True)
    pr_url = Column(Text, nullable=True)
    pr_number = Column(Integer, nullable=True)
    sandbox_result = Column(JSONB, nullable=True)           # {passed, logs, exit_code, duration_ms}
    omium_trace_id = Column(String(256), nullable=True)
    slack_ts = Column(String(128), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))
    resolved_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    repo = relationship("Repo", back_populates="jobs")
    sandbox_runs = relationship("SandboxRun", back_populates="job", cascade="all, delete-orphan")
    clone_report = relationship("CloneReport", back_populates="job", uselist=False, cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<Job {self.job_type} status={self.status}>"


class SandboxRun(Base):
    __tablename__ = "sandbox_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id = Column(UUID(as_uuid=True), ForeignKey("jobs.id"), nullable=False, index=True)
    container_id = Column(String(128), nullable=True)
    image_used = Column(String(256), nullable=True)
    test_command = Column(Text, nullable=True)
    exit_code = Column(Integer, nullable=True)
    stdout = Column(Text, nullable=True)
    stderr = Column(Text, nullable=True)
    screenshot_path = Column(Text, nullable=True)
    passed = Column(Boolean, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    job = relationship("Job", back_populates="sandbox_runs")

    def __repr__(self) -> str:
        return f"<SandboxRun job={self.job_id} passed={self.passed}>"


class FixPattern(Base):
    __tablename__ = "fix_patterns"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    pinecone_id = Column(String(256), unique=True, nullable=True)
    repo_id = Column(UUID(as_uuid=True), ForeignKey("repos.id"), nullable=True)
    issue_type = Column(String(128), nullable=False)        # sql_injection | xss | outdated_dependency
    language = Column(String(64), nullable=True)
    code_before = Column(Text, nullable=True)
    code_after = Column(Text, nullable=True)
    fix_description = Column(Text, nullable=True)
    test_result = Column(Boolean, nullable=True)
    confidence = Column(Float, nullable=True)
    pattern_metadata = Column("metadata", JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    def __repr__(self) -> str:
        return f"<FixPattern {self.issue_type} confidence={self.confidence}>"
