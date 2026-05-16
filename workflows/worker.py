"""
NEXUS — Temporal worker entry point.

Registers all workflows and activities, connects to real Temporal server.
Run: python -m nexus.workflows.worker
"""

from __future__ import annotations
import asyncio
from temporalio.client import Client
from temporalio.worker import Worker

from nexus.config import get_settings
from nexus.tracing.structured_logger import get_logger
from nexus.tracing.omium_client import init_omium

# Import workflows
from nexus.workflows.fix_workflow import FixWorkflow
from nexus.workflows.security_workflow import SecurityWorkflow
from nexus.workflows.dependency_workflow import DependencyWorkflow

# Import activities
from nexus.workflows.activities import (
    investigate_activity,
    update_job_status_activity,
    notify_activity,
    get_repo_config_activity,
    merge_pr_activity,
    store_pattern_activity,
    clone_repo_activity,
    analyze_repo_activity,
    save_clone_report_activity,
)

logger = get_logger("temporal_worker")


async def main():
    """Start the Temporal worker — retries until Temporal is reachable."""
    settings = get_settings()

    # Initialize Omium tracing
    init_omium()

    logger.info("worker_connecting", host=settings.temporal_host, namespace=settings.temporal_namespace)

    # Retry connecting to Temporal with exponential backoff
    max_attempts = 10
    for attempt in range(1, max_attempts + 1):
        try:
            client = await Client.connect(
                settings.temporal_host,
                namespace=settings.temporal_namespace,
            )
            break
        except Exception as e:
            wait = min(2 ** attempt, 30)
            logger.warning(
                "temporal_connect_failed",
                attempt=attempt,
                max=max_attempts,
                error=str(e)[:120],
                retry_in=f"{wait}s",
            )
            if attempt == max_attempts:
                logger.error("temporal_connect_gave_up")
                raise
            await asyncio.sleep(wait)

    worker = Worker(
        client,
        task_queue=settings.temporal_task_queue,
        workflows=[FixWorkflow, SecurityWorkflow, DependencyWorkflow],
        activities=[
            investigate_activity,
            update_job_status_activity,
            notify_activity,
            get_repo_config_activity,
            merge_pr_activity,
            store_pattern_activity,
            clone_repo_activity,
            analyze_repo_activity,
            save_clone_report_activity,
        ],
    )

    logger.info("worker_started", task_queue=settings.temporal_task_queue)
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
