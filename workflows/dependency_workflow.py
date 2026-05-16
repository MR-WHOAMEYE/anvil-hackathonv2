"""
NEXUS — Dependency Workflow (Temporal).

Crash-safe workflow for dependency updates.
"""

from __future__ import annotations
from datetime import timedelta
from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from nexus.config import get_settings


@workflow.defn
class DependencyWorkflow:
    @workflow.run
    async def run(self, job_id: str, repo_id: str, repo_name: str,
                  default_branch: str, github_token: str,
                  context: dict | None = None) -> dict:
        context = context or {}

        # ── Phase 0: Clone & analyze repo ───────────────────────
        clone_data = await workflow.execute_activity(
            "clone_repo_activity",
            args=[job_id, repo_id, repo_name, default_branch, github_token,
                  context.get("trigger", "manual")],
            start_to_close_timeout=timedelta(minutes=3),
            retry_policy=RetryPolicy(maximum_attempts=1),
        )
        analysis_data = await workflow.execute_activity(
            "analyze_repo_activity",
            args=[job_id, clone_data],
            start_to_close_timeout=timedelta(minutes=3),
            retry_policy=RetryPolicy(maximum_attempts=1),
        )
        analysis_data["clone_path"] = clone_data.get("clone_path")
        await workflow.execute_activity(
            "save_clone_report_activity",
            args=[job_id, analysis_data],
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=RetryPolicy(maximum_attempts=2),
        )

        await workflow.execute_activity(
            "update_job_status_activity",
            args=[job_id, "investigating", {}],
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=2),
        )

        try:
            result = await workflow.execute_activity(
                "investigate_activity",
                args=[job_id, repo_name, default_branch, github_token, "dependency", context],
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=RetryPolicy(maximum_attempts=2),
            )
        except Exception as e:
            await workflow.execute_activity(
                "update_job_status_activity",
                args=[job_id, "failed", {"error_message": str(e)}],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=2),
            )
            return {"status": "failed", "error": str(e)}

        status = result.get("status", "failed")
        pr_data = result.get("pr_data", {})
        sandbox = result.get("sandbox_result", {})

        await workflow.execute_activity(
            "update_job_status_activity",
            args=[job_id, status, {
                "pr_url": pr_data.get("url"),
                "pr_number": pr_data.get("number"),
                "fix_branch": result.get("fix_branch"),
                "sandbox_result": sandbox,
            }],
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=2),
        )

        if pr_data.get("url"):
            repo_config = await workflow.execute_activity(
                "get_repo_config_activity",
                args=[repo_id],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=2),
            )
            await workflow.execute_activity(
                "notify_activity",
                args=[job_id, repo_name, repo_config.get("slack_webhook_url"),
                      pr_data, "dependency", 0.9, sandbox.get("passed", False)],
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=RetryPolicy(maximum_attempts=2),
            )

        return {"status": status, "pr_url": pr_data.get("url")}


async def start_dependency_workflow(job_id: str, repo_id: str, repo_name: str,
                                    default_branch: str, github_token: str,
                                    context: dict | None = None) -> str:
    from temporalio.client import Client
    settings = get_settings()
    client = await Client.connect(settings.temporal_host, namespace=settings.temporal_namespace)
    workflow_id = f"deps-{job_id}"
    await client.start_workflow(
        DependencyWorkflow.run,
        args=[job_id, repo_id, repo_name, default_branch, github_token, context or {}],
        id=workflow_id,
        task_queue=settings.temporal_task_queue,
    )
    return workflow_id
