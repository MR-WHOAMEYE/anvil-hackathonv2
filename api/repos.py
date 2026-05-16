"""
NEXUS — Repo CRUD API.

All data comes from real PostgreSQL + real GitHub API.
"""

from __future__ import annotations

from uuid import UUID
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from nexus.models.database import get_db
from nexus.models.repo import Repo
from nexus.models.user import User
from nexus.auth.jwt_handler import get_current_user

router = APIRouter(prefix="/api/repos", tags=["repos"])


# ── Schemas ─────────────────────────────────────────────────
class RepoOut(BaseModel):
    id: UUID
    full_name: str
    github_repo_id: int
    default_branch: str
    is_active: bool
    auto_merge: bool
    slack_webhook_url: str | None
    scan_frequency: str
    languages: list[str]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RepoConfigUpdate(BaseModel):
    is_active: bool | None = None
    auto_merge: bool | None = None
    slack_webhook_url: str | None = None
    scan_frequency: str | None = None


class TriggerResponse(BaseModel):
    job_id: str
    workflow_id: str
    status: str


# ── Endpoints ───────────────────────────────────────────────
@router.get("", response_model=list[RepoOut])
async def list_repos(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all repos belonging to the authenticated user."""
    repos = db.query(Repo).filter(Repo.user_id == user.id).order_by(Repo.full_name).all()
    return repos


@router.get("/{repo_id}", response_model=RepoOut)
async def get_repo(
    repo_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get a single repo by ID. User must own it."""
    repo = db.query(Repo).filter(Repo.id == repo_id, Repo.user_id == user.id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repo not found or access denied")
    return repo


@router.post("/{repo_id}/configure", response_model=RepoOut)
async def configure_repo(
    repo_id: UUID,
    config: RepoConfigUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update repo configuration. User must own the repo."""
    repo = db.query(Repo).filter(Repo.id == repo_id, Repo.user_id == user.id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repo not found or access denied")

    if config.is_active is not None:
        repo.is_active = config.is_active
    if config.auto_merge is not None:
        repo.auto_merge = config.auto_merge
    if config.slack_webhook_url is not None:
        repo.slack_webhook_url = config.slack_webhook_url
    if config.scan_frequency is not None:
        if config.scan_frequency not in ("daily", "on_push", "on_issue"):
            raise HTTPException(status_code=400, detail="Invalid scan frequency")
        repo.scan_frequency = config.scan_frequency

    repo.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(repo)
    return repo


@router.post("/{repo_id}/trigger", response_model=TriggerResponse)
async def trigger_job(
    repo_id: UUID,
    job_type: str = "bug_fix",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Manually trigger a Temporal workflow for this repo.
    Creates a Job record and starts the workflow.
    """
    from nexus.models.job import Job
    from nexus.workflows.fix_workflow import start_fix_workflow
    from nexus.workflows.security_workflow import start_security_workflow
    from nexus.workflows.dependency_workflow import start_dependency_workflow

    repo = db.query(Repo).filter(Repo.id == repo_id, Repo.user_id == user.id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repo not found or access denied")

    if not repo.is_active:
        raise HTTPException(status_code=400, detail="Repo is not active — configure it first")

    active_statuses = ("pending", "investigating", "sandboxing")
    existing_active_job = (
        db.query(Job)
        .filter(
            Job.repo_id == repo.id,
            Job.job_type == job_type,
            Job.status.in_(active_statuses),
        )
        .order_by(Job.created_at.desc())
        .first()
    )
    if existing_active_job:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "A similar job is already in progress",
                "existing_job_id": str(existing_active_job.id),
                "existing_status": existing_active_job.status,
            },
        )

    # Create job record
    job = Job(
        repo_id=repo.id,
        job_type=job_type,
        trigger="manual",
        status="pending",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    # Start Temporal workflow
    workflow_starters = {
        "bug_fix": start_fix_workflow,
        "security": start_security_workflow,
        "dependency": start_dependency_workflow,
    }

    starter = workflow_starters.get(job_type)
    if not starter:
        job.status = "failed"
        job.error_message = f"Unknown job type: {job_type}"
        job.resolved_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(status_code=400, detail=f"Unknown job type: {job_type}")

    try:
        workflow_id = await starter(
            job_id=str(job.id),
            repo_id=str(repo.id),
            repo_name=repo.full_name,
            default_branch=repo.default_branch,
            github_token=user.github_token,
        )
    except Exception as e:
        job.status = "failed"
        job.error_message = f"Failed to start Temporal workflow: {e}"
        job.resolved_at = datetime.now(timezone.utc)
        job.updated_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(status_code=502, detail=job.error_message) from e

    return TriggerResponse(
        job_id=str(job.id),
        workflow_id=workflow_id,
        status="pending",
    )
