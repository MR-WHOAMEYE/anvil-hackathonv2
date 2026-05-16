"""
NEXUS — Clone Reports API.

Read-only endpoints for accessing repo clone analysis reports.
Reports are created automatically inside each Temporal workflow (Phase 0).
"""

from __future__ import annotations

from uuid import UUID
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import desc

from nexus.models.database import get_db
from nexus.models.clone_report import CloneReport
from nexus.models.repo import Repo
from nexus.models.job import Job
from nexus.models.user import User
from nexus.auth.jwt_handler import get_current_user

router = APIRouter(prefix="/api/clone-reports", tags=["clone-reports"])


# ── Schemas ──────────────────────────────────────────────────

class CloneReportSummary(BaseModel):
    id: UUID
    job_id: UUID
    repo_id: UUID
    repo_name: str | None = None
    job_type: str | None = None
    trigger: str
    commit_sha: str | None
    branch: str | None
    status: str
    created_at: datetime
    completed_at: datetime | None

    model_config = {"from_attributes": True}


class CloneReportDetail(CloneReportSummary):
    report: dict | None
    error_message: str | None


# ── Endpoints ────────────────────────────────────────────────

@router.get("", response_model=list[CloneReportSummary])
async def list_clone_reports(
    status: str | None = None,
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all clone reports for the authenticated user's repos."""
    # Build a subquery of repo_ids owned by this user
    repo_ids = [r.id for r in db.query(Repo.id).filter(Repo.user_id == user.id).all()]
    if not repo_ids:
        return []

    q = (
        db.query(CloneReport, Repo.full_name, Job.job_type)
        .join(Repo, CloneReport.repo_id == Repo.id)
        .join(Job, CloneReport.job_id == Job.id)
        .filter(CloneReport.repo_id.in_(repo_ids))
        .order_by(desc(CloneReport.created_at))
        .offset(offset)
        .limit(limit)
    )
    if status:
        q = q.filter(CloneReport.status == status)

    results = []
    for cr, repo_name, job_type in q.all():
        data = CloneReportSummary.model_validate(cr)
        data.repo_name = repo_name
        data.job_type = job_type
        results.append(data)
    return results


@router.get("/{report_id}", response_model=CloneReportDetail)
async def get_clone_report(
    report_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get a single clone report by ID (JSON)."""
    repo_ids = [r.id for r in db.query(Repo.id).filter(Repo.user_id == user.id).all()]

    row = (
        db.query(CloneReport, Repo.full_name, Job.job_type)
        .join(Repo, CloneReport.repo_id == Repo.id)
        .join(Job, CloneReport.job_id == Job.id)
        .filter(CloneReport.id == report_id, CloneReport.repo_id.in_(repo_ids))
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Clone report not found")

    cr, repo_name, job_type = row
    data = CloneReportDetail.model_validate(cr)
    data.repo_name = repo_name
    data.job_type = job_type
    return data


@router.get("/{report_id}/markdown", response_class=PlainTextResponse)
async def get_clone_report_markdown(
    report_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get the markdown report text for a clone report."""
    repo_ids = [r.id for r in db.query(Repo.id).filter(Repo.user_id == user.id).all()]

    cr = (
        db.query(CloneReport)
        .join(Repo, CloneReport.repo_id == Repo.id)
        .filter(CloneReport.id == report_id, CloneReport.repo_id.in_(repo_ids))
        .first()
    )
    if not cr:
        raise HTTPException(status_code=404, detail="Clone report not found")

    if cr.status != "done" or not cr.report_md:
        raise HTTPException(
            status_code=202,
            detail=f"Report not ready yet — current status: {cr.status}",
        )

    return cr.report_md
