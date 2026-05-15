"""
NEXUS — Temporal activities.

Each activity is a unit of work that Temporal can retry independently.
Activities use real APIs — zero mocks.
"""

from __future__ import annotations
from datetime import datetime, timezone
from temporalio import activity
from nexus.tracing.structured_logger import get_logger

logger = get_logger("activities")


@activity.defn
async def investigate_activity(job_id: str, repo_name: str, default_branch: str,
                               github_token: str, job_type: str, context: dict) -> dict:
    """Phase 1: Investigate the issue using the appropriate agent."""
    from nexus.agents.bug_fix_agent import BugFixAgent
    from nexus.agents.security_agent import SecurityAgent
    from nexus.agents.dependency_agent import DependencyAgent

    logger.info("investigate_start", job_id=job_id, repo=repo_name, job_type=job_type)

    ctx = {
        "github_token": github_token,
        "default_branch": default_branch,
        "language": context.get("language", "python"),
        "issue_title": context.get("issue_title", f"Automated {job_type}"),
        "issue_body": context.get("issue_body", ""),
    }

    agents = {
        "bug_fix": BugFixAgent,
        "security": SecurityAgent,
        "dependency": DependencyAgent,
    }

    agent_cls = agents.get(job_type, BugFixAgent)
    agent = agent_cls(job_id=job_id, repo_name=repo_name)
    result = await agent.run(ctx)

    logger.info("investigate_complete", job_id=job_id, status=result.get("status"))
    return result


@activity.defn
async def update_job_status_activity(job_id: str, status: str,
                                     extra: dict | None = None) -> None:
    """Update job status in PostgreSQL."""
    from nexus.models.database import SessionLocal
    from nexus.models.job import Job

    db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if job:
            job.status = status
            job.updated_at = datetime.now(timezone.utc)
            if extra:
                if "confidence" in extra:
                    job.confidence = extra["confidence"]
                if "pr_url" in extra:
                    job.pr_url = extra["pr_url"]
                if "pr_number" in extra:
                    job.pr_number = extra["pr_number"]
                if "fix_branch" in extra:
                    job.fix_branch = extra["fix_branch"]
                if "sandbox_result" in extra:
                    job.sandbox_result = extra["sandbox_result"]
                if "error_message" in extra:
                    job.error_message = extra["error_message"]
                if "hypothesis" in extra:
                    job.hypothesis = extra["hypothesis"]
                if "omium_trace_id" in extra:
                    job.omium_trace_id = extra["omium_trace_id"]
            if status in ("merged", "failed", "escalated"):
                job.resolved_at = datetime.now(timezone.utc)
            db.commit()
            logger.info("job_status_updated", job_id=job_id, status=status)
    finally:
        db.close()


@activity.defn
async def notify_activity(job_id: str, repo_name: str, webhook_url: str | None,
                          pr_data: dict, job_type: str, confidence: float,
                          sandbox_passed: bool) -> None:
    """Send real Slack notification."""
    from nexus.tools.slack_tools import SlackTools

    slack = SlackTools()
    slack.post_pr_notification(
        webhook_url=webhook_url,
        repo_name=repo_name,
        job_type=job_type,
        pr_url=pr_data.get("url", ""),
        pr_number=pr_data.get("number", 0),
        confidence=confidence,
        sandbox_passed=sandbox_passed,
        branch_name=pr_data.get("branch", "nexus/fix"),
    )


@activity.defn
async def get_repo_config_activity(repo_id: str) -> dict:
    """Fetch repo config from PostgreSQL."""
    from nexus.models.database import SessionLocal
    from nexus.models.repo import Repo

    db = SessionLocal()
    try:
        repo = db.query(Repo).filter(Repo.id == repo_id).first()
        if repo:
            return {
                "auto_merge": repo.auto_merge,
                "slack_webhook_url": repo.slack_webhook_url,
                "full_name": repo.full_name,
                "default_branch": repo.default_branch,
            }
        return {}
    finally:
        db.close()


@activity.defn
async def merge_pr_activity(repo_name: str, pr_number: int, github_token: str) -> bool:
    """Merge a real PR on GitHub (only if auto_merge is enabled)."""
    from nexus.tools.github_tools import GitHubTools

    gh = GitHubTools(github_token)
    return gh.merge_pr(repo_name, pr_number)


@activity.defn
async def store_pattern_activity(job_id: str, repo_name: str, issue_type: str,
                                 language: str, fix_description: str,
                                 confidence: float, sandbox_passed: bool) -> None:
    """Store fix pattern in Pinecone memory."""
    from nexus.memory.pattern_index import PatternIndex

    idx = PatternIndex()
    if sandbox_passed:
        idx.store_fix(job_id, repo_name, issue_type, language,
                      fix_description, confidence, sandbox_passed)
    else:
        idx.store_failure(job_id, repo_name, issue_type, language, fix_description)
