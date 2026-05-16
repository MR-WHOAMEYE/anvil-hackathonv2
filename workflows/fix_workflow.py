"""
NEXUS — Fix Workflow (Temporal).

Crash-safe, deterministic workflow for bug fixes.
Phases: investigate → update status → notify → (optional) merge.
"""

from __future__ import annotations
from datetime import timedelta
from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from nexus.config import get_settings


@workflow.defn
class FixWorkflow:
    """Temporal workflow for autonomous bug fixes."""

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

        # Phase 1: Update status to investigating
        await workflow.execute_activity(
            "update_job_status_activity",
            args=[job_id, "investigating", {}],
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=2),
        )

        # Phase 2: Run the agent
        try:
            result = await workflow.execute_activity(
                "investigate_activity",
                args=[job_id, repo_name, default_branch, github_token, "bug_fix", context],
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=RetryPolicy(maximum_attempts=2),
            )
        except Exception as e:
            await workflow.execute_activity(
                "update_job_status_activity",
                args=[job_id, "failed", {"error_message": str(e)}],
                start_to_close_timeout=timedelta(seconds=10),
            )
            return {"status": "failed", "error": str(e)}

        status = result.get("status", "failed")
        pr_data = result.get("pr_data", {})
        sandbox = result.get("sandbox_result", {})

        # Phase 3: Update job with results
        await workflow.execute_activity(
            "update_job_status_activity",
            args=[job_id, status, {
                "confidence": result.get("confidence"),
                "pr_url": pr_data.get("url"),
                "pr_number": pr_data.get("number"),
                "fix_branch": result.get("fix_branch"),
                "sandbox_result": sandbox,
                "hypothesis": result.get("diagnosis", "")[:1000],
            }],
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=2),
        )

        # Phase 4: Notify via Slack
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
                      pr_data, "bug_fix", result.get("confidence", 0),
                      sandbox.get("passed", False)],
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=RetryPolicy(maximum_attempts=2),
            )

            # Phase 5: Auto-merge if enabled
            if repo_config.get("auto_merge") and sandbox.get("passed"):
                await workflow.execute_activity(
                    "merge_pr_activity",
                    args=[repo_name, pr_data["number"], github_token],
                    start_to_close_timeout=timedelta(minutes=5),
                    retry_policy=RetryPolicy(maximum_attempts=2),
                )
                await workflow.execute_activity(
                    "update_job_status_activity",
                    args=[job_id, "merged", {}],
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(maximum_attempts=2),
                )

        # Phase 6: Store pattern in Pinecone
        await workflow.execute_activity(
            "store_pattern_activity",
            args=[job_id, repo_name, "bug_fix", context.get("language", "python"),
                  result.get("diagnosis", "")[:500],
                  result.get("confidence", 0), sandbox.get("passed", False)],
            start_to_close_timeout=timedelta(minutes=3),
            retry_policy=RetryPolicy(maximum_attempts=3),
        )

        return {"status": status, "pr_url": pr_data.get("url")}


async def start_fix_workflow(job_id: str, repo_id: str, repo_name: str,
                             default_branch: str, github_token: str,
                             context: dict | None = None) -> str:
    """Start a FixWorkflow on the real Temporal server."""
    from temporalio.client import Client
    settings = get_settings()
    client = await Client.connect(settings.temporal_host, namespace=settings.temporal_namespace)
    workflow_id = f"fix-{job_id}"
    await client.start_workflow(
        FixWorkflow.run,
        args=[job_id, repo_id, repo_name, default_branch, github_token, context or {}],
        id=workflow_id,
        task_queue=settings.temporal_task_queue,
    )
    return workflow_id
