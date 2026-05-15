"""
NEXUS — Dashboard API.

Aggregate metrics from real PostgreSQL data.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import func

from nexus.models.database import get_db
from nexus.models.job import Job
from nexus.models.repo import Repo
from nexus.models.user import User
from nexus.auth.jwt_handler import get_current_user

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


class DashboardMetrics(BaseModel):
    total_repos: int
    active_repos: int
    total_jobs: int
    active_jobs: int
    prs_opened: int
    prs_merged: int
    sandbox_pass_rate: float
    jobs_by_type: dict[str, int]
    jobs_by_status: dict[str, int]
    recent_prs: list[dict]


def _compute_dashboard(db: Session, user_id) -> DashboardMetrics:
    """All DB work in one synchronous block — avoids repeated event-loop yields."""
    # ── 1. Repos (single query, iterate once) ─────────────────
    all_repos = db.query(Repo).filter(Repo.user_id == user_id).all()
    total_repos = len(all_repos)
    active_repos = sum(1 for r in all_repos if r.is_active)
    repo_ids = [r.id for r in all_repos]
    repo_map = {r.id: r.full_name for r in all_repos}

    if not repo_ids:
        return DashboardMetrics(
            total_repos=total_repos, active_repos=active_repos,
            total_jobs=0, active_jobs=0, prs_opened=0, prs_merged=0,
            sandbox_pass_rate=0.0, jobs_by_type={}, jobs_by_status={},
            recent_prs=[],
        )

    # ── 2. Aggregate counts in one round-trip each ─────────────
    active_statuses = ("pending", "investigating", "sandboxing")

    total_jobs: int = db.query(func.count(Job.id)).filter(
        Job.repo_id.in_(repo_ids)).scalar() or 0
    active_jobs: int = db.query(func.count(Job.id)).filter(
        Job.repo_id.in_(repo_ids),
        Job.status.in_(active_statuses),
    ).scalar() or 0
    prs_opened: int = db.query(func.count(Job.id)).filter(
        Job.repo_id.in_(repo_ids),
        Job.pr_url.isnot(None),
    ).scalar() or 0
    prs_merged: int = db.query(func.count(Job.id)).filter(
        Job.repo_id.in_(repo_ids),
        Job.status == "merged",
    ).scalar() or 0

    # ── 3. Sandbox pass rate (only fetch sandbox_result column) ─
    sandbox_rows = db.query(Job.sandbox_result).filter(
        Job.repo_id.in_(repo_ids),
        Job.sandbox_result.isnot(None),
    ).all()
    passed = sum(1 for (r,) in sandbox_rows if r and r.get("passed"))
    sandbox_pass_rate = (passed / len(sandbox_rows) * 100) if sandbox_rows else 0.0

    # ── 4. Group-by counts ─────────────────────────────────────
    type_counts = (
        db.query(Job.job_type, func.count(Job.id))
        .filter(Job.repo_id.in_(repo_ids))
        .group_by(Job.job_type)
        .all()
    )
    jobs_by_type = {t: c for t, c in type_counts}

    status_counts = (
        db.query(Job.status, func.count(Job.id))
        .filter(Job.repo_id.in_(repo_ids))
        .group_by(Job.status)
        .all()
    )
    jobs_by_status = {s: c for s, c in status_counts}

    # ── 5. Recent PRs — single JOIN query, no per-row lookup ───
    recent_pr_jobs = (
        db.query(Job)
        .filter(
            Job.repo_id.in_(repo_ids),
            Job.pr_url.isnot(None),
        )
        .order_by(Job.updated_at.desc())
        .limit(10)
        .all()
    )
    recent_prs = [
        {
            "job_id": str(j.id),
            "repo_name": repo_map.get(j.repo_id, "unknown"),  # dict lookup, no DB
            "job_type": j.job_type,
            "pr_url": j.pr_url,
            "pr_number": j.pr_number,
            "status": j.status,
            "confidence": j.confidence,
            "created_at": j.created_at.isoformat() if j.created_at else None,
        }
        for j in recent_pr_jobs
    ]

    return DashboardMetrics(
        total_repos=total_repos,
        active_repos=active_repos,
        total_jobs=total_jobs,
        active_jobs=active_jobs,
        prs_opened=prs_opened,
        prs_merged=prs_merged,
        sandbox_pass_rate=round(sandbox_pass_rate, 1),
        jobs_by_type=jobs_by_type,
        jobs_by_status=jobs_by_status,
        recent_prs=recent_prs,
    )


@router.get("", response_model=DashboardMetrics)
async def get_dashboard(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Aggregated dashboard metrics from real data."""
    return _compute_dashboard(db, user.id)
