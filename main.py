"""
NEXUS Autonomous Engineer — FastAPI Application.

Main entry point: OAuth routes, webhook handlers, API routes, dashboard.
All data from real PostgreSQL, Redis, GitHub, Temporal.
"""

from __future__ import annotations

import hmac
import hashlib
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from nexus.config import get_settings
from nexus.models.database import Base, engine, get_db
from nexus.tracing.omium_client import init_omium
from nexus.tracing.structured_logger import get_logger

# Route imports
from nexus.auth.github_oauth import router as auth_router
from nexus.api.repos import router as repos_router
from nexus.api.jobs import router as jobs_router
from nexus.api.dashboard import router as dashboard_router
from nexus.api.clone_reports import router as clone_reports_router

logger = get_logger("main")
settings = get_settings()

# Jinja2 templates
templates = Jinja2Templates(directory="nexus/dashboard/templates")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown lifecycle."""
    # ── Startup ─────────────────────────────────────────────
    logger.info("nexus_starting", app_url=settings.app_url)

    # Create tables if they don't exist
    Base.metadata.create_all(bind=engine)
    logger.info("database_ready")

    # Initialize Omium tracing
    init_omium()

    # Initialize Pinecone index
    try:
        from nexus.memory.pinecone_store import init_pinecone_index
        init_pinecone_index()
    except Exception as e:
        logger.warning("pinecone_init_skipped", error=str(e))

    logger.info("nexus_ready")
    yield

    # ── Shutdown ────────────────────────────────────────────
    logger.info("nexus_shutting_down")


# ── FastAPI app ─────────────────────────────────────────────
app = FastAPI(
    title="NEXUS Autonomous Engineer",
    description="AI-powered autonomous software engineer that fixes bugs, patches vulnerabilities, and updates dependencies.",
    version="1.0.0",
    lifespan=lifespan,
)

# ── CORS ────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Static files ────────────────────────────────────────────
app.mount("/static", StaticFiles(directory="nexus/dashboard/static"), name="static")

# ── Routers ─────────────────────────────────────────────────
app.include_router(auth_router)
app.include_router(repos_router)
app.include_router(jobs_router)
app.include_router(dashboard_router)
app.include_router(clone_reports_router)


# ── Dashboard HTML routes ───────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    """Landing page / login."""
    return templates.TemplateResponse("login.html", {
        "request": request,
        "github_client_id": settings.github_client_id,
        "app_url": settings.app_url,
    })


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request, token: str | None = None):
    """Main dashboard — requires JWT token."""
    return templates.TemplateResponse("index.html", {
        "request": request,
        "token": token or "",
        "app_url": settings.app_url,
    })


# ── GitHub Webhook Handler ──────────────────────────────────
@app.post("/webhook/github")
async def github_webhook(request: Request, db: Session = Depends(get_db)):
    """
    Handle real GitHub webhook events.
    Triggers workflows from push and issue events.
    """
    body = await request.body()
    event = request.headers.get("X-GitHub-Event", "")

    logger.info("webhook_received", event=event)

    if event == "push":
        payload = json.loads(body)
        repo_data = payload.get("repository", {})

        from nexus.models.repo import Repo
        from nexus.models.job import Job
        repo = db.query(Repo).filter(Repo.github_repo_id == repo_data.get("id")).first()

        if repo and repo.is_active:
            from nexus.models.user import User
            user = db.query(User).filter(User.id == repo.user_id).first()
            if user:
                # Avoid duplicate push-triggered runs while one is active.
                active_statuses = ("pending", "investigating", "sandboxing")
                existing_active_job = (
                    db.query(Job)
                    .filter(
                        Job.repo_id == repo.id,
                        Job.job_type == "security",
                        Job.status.in_(active_statuses),
                    )
                    .order_by(Job.created_at.desc())
                    .first()
                )
                if existing_active_job:
                    return {
                        "status": "skip",
                        "reason": "active_job_exists",
                        "job_id": str(existing_active_job.id),
                    }

                head_commit = payload.get("head_commit", {})
                job = Job(
                    repo_id=repo.id,
                    job_type="security",
                    trigger="webhook",
                    status="pending",
                )
                db.add(job)
                db.commit()
                db.refresh(job)

                from nexus.workflows.security_workflow import start_security_workflow
                await start_security_workflow(
                    job_id=str(job.id),
                    repo_id=str(repo.id),
                    repo_name=repo.full_name,
                    default_branch=repo.default_branch,
                    github_token=user.github_token,
                    context={
                        "event": "push",
                        "before": payload.get("before"),
                        "after": payload.get("after"),
                        "ref": payload.get("ref"),
                        "commit_message": head_commit.get("message", ""),
                        "commit_url": head_commit.get("url", ""),
                        "pusher": (payload.get("pusher") or {}).get("name", ""),
                    },
                )
                logger.info("webhook_push_triggered_workflow", repo=repo.full_name)
                return {"status": "triggered", "job_id": str(job.id)}

    if event == "issues":
        payload = json.loads(body)
        action = payload.get("action")
        issue = payload.get("issue", {})
        labels = [l["name"] for l in issue.get("labels", [])]
        repo_data = payload.get("repository", {})

        if action in ("opened", "labeled") and "bug" in labels:
            from nexus.models.repo import Repo
            from nexus.models.job import Job

            repo = db.query(Repo).filter(
                Repo.github_repo_id == repo_data.get("id")
            ).first()

            if repo and repo.is_active:
                from nexus.models.user import User
                user = db.query(User).filter(User.id == repo.user_id).first()
                if not user:
                    return {"status": "skip", "reason": "user_not_found"}

                job = Job(
                    repo_id=repo.id,
                    job_type="bug_fix",
                    trigger="webhook",
                    status="pending",
                )
                db.add(job)
                db.commit()
                db.refresh(job)

                from nexus.workflows.fix_workflow import start_fix_workflow
                await start_fix_workflow(
                    job_id=str(job.id),
                    repo_id=str(repo.id),
                    repo_name=repo.full_name,
                    default_branch=repo.default_branch,
                    github_token=user.github_token,
                    context={
                        "issue_title": issue.get("title", ""),
                        "issue_body": issue.get("body", ""),
                        "issue_number": issue.get("number"),
                    },
                )

                logger.info("webhook_triggered_workflow",
                            repo=repo.full_name, issue=issue.get("number"))
                return {"status": "triggered", "job_id": str(job.id)}

    return {"status": "ignored", "event": event}


# ── Health check ────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "healthy", "service": "nexus-autonomous-engineer"}
