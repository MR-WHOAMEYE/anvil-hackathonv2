"""
NEXUS — Jobs API.

Real job data from PostgreSQL. No mocks.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import desc

from nexus.models.database import get_db
from nexus.models.job import Job, SandboxRun
from nexus.models.repo import Repo
from nexus.models.user import User
from nexus.models.clone_report import CloneReport
from nexus.auth.jwt_handler import get_current_user

router = APIRouter(prefix="/api/jobs", tags=["jobs"])
_executor = ThreadPoolExecutor(max_workers=4)


# ── Schemas ─────────────────────────────────────────────────
class SandboxRunOut(BaseModel):
    id: UUID
    container_id: str | None
    image_used: str | None
    test_command: str | None
    exit_code: int | None
    stdout: str | None
    stderr: str | None
    passed: bool | None
    started_at: datetime | None
    completed_at: datetime | None

    model_config = {"from_attributes": True}


class JobOut(BaseModel):
    id: UUID
    repo_id: UUID
    repo_name: str | None = None
    job_type: str
    trigger: str
    status: str
    confidence: float | None
    hypothesis: str | None
    fix_branch: str | None
    pr_url: str | None
    pr_number: int | None
    sandbox_result: dict | None
    omium_trace_id: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    # Clone report phase info (Phase 0)
    clone_report_id: UUID | None = None
    clone_report_status: str | None = None

    model_config = {"from_attributes": True}


# ── Endpoints ───────────────────────────────────────────────
@router.get("", response_model=list[JobOut])
async def list_jobs(
    status: str | None = None,
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List jobs for the authenticated user's repos."""
    def _query():
        # JOIN repo + LEFT JOIN clone_reports to get Phase 0 status
        rows = (
            db.query(Job, Repo.full_name, CloneReport.id, CloneReport.status)
            .join(Repo, Job.repo_id == Repo.id)
            .outerjoin(CloneReport, CloneReport.job_id == Job.id)
            .filter(Repo.user_id == user.id)
            .order_by(desc(Job.created_at))
            .offset(offset)
            .limit(limit)
        )
        if status:
            rows = rows.filter(Job.status == status)
        result = []
        for job, repo_name, cr_id, cr_status in rows.all():
            data = JobOut.model_validate(job)
            data.repo_name = repo_name
            data.clone_report_id = cr_id
            data.clone_report_status = cr_status
            result.append(data)
        return result

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _query)


@router.get("/{job_id}", response_model=JobOut)
async def get_job(
    job_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get a single job by ID."""
    def _query():
        row = (
            db.query(Job, Repo.full_name, CloneReport.id, CloneReport.status)
            .join(Repo, Job.repo_id == Repo.id)
            .outerjoin(CloneReport, CloneReport.job_id == Job.id)
            .filter(Job.id == job_id, Repo.user_id == user.id)
            .first()
        )
        if not row:
            return None
        job, repo_name, cr_id, cr_status = row
        data = JobOut.model_validate(job)
        data.repo_name = repo_name
        data.clone_report_id = cr_id
        data.clone_report_status = cr_status
        return data

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(_executor, _query)
    if result is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return result


@router.get("/{job_id}/sandbox-runs", response_model=list[SandboxRunOut])
async def get_job_sandbox_runs(
    job_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get all sandbox runs for a job."""
    job = (
        db.query(Job)
        .join(Repo, Job.repo_id == Repo.id)
        .filter(Job.id == job_id, Repo.user_id == user.id)
        .first()
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    runs = db.query(SandboxRun).filter(SandboxRun.job_id == job_id).order_by(SandboxRun.started_at).all()
    return runs


@router.get("/{job_id}/logs")
async def get_job_logs(
    job_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get combined sandbox logs for a job."""
    job = (
        db.query(Job)
        .join(Repo, Job.repo_id == Repo.id)
        .filter(Job.id == job_id, Repo.user_id == user.id)
        .first()
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    runs = db.query(SandboxRun).filter(SandboxRun.job_id == job_id).all()
    logs = []
    for run in runs:
        logs.append({
            "run_id": str(run.id),
            "stdout": run.stdout or "",
            "stderr": run.stderr or "",
            "exit_code": run.exit_code,
            "passed": run.passed,
        })

    return {"job_id": str(job_id), "logs": logs}
