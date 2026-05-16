"""
NEXUS — Dependency Agent.

Orchestrates the dependency_graph LangGraph for version updates.
"""

from __future__ import annotations
from nexus.agents.base_agent import BaseAgent
from nexus.graph.dependency_graph import build_dependency_graph
from nexus.tracing.omium_client import OmiumSpan


class DependencyAgent(BaseAgent):
    def __init__(self, job_id: str, repo_name: str):
        super().__init__("dependency_agent", job_id, repo_name)
        self.graph = build_dependency_graph()

    async def run(self, context: dict) -> dict:
        with OmiumSpan("dependency_agent_run", {"job_id": self.job_id, "repo": self.repo_name}):
            self.logger.info("dependency_update_start")
            initial_state = {
                "repo_name": self.repo_name,
                "default_branch": context.get("default_branch", "main"),
                "github_token": context["github_token"],
                "language": context.get("language", "python"),
            }
            result = await self.graph.ainvoke(initial_state)

            if result.get("status") == "pr_opened":
                self.store_result(
                    issue_type="dependency", language=context.get("language", "python"),
                    fix_description="Dependency version update",
                    confidence=0.9, sandbox_passed=result.get("sandbox_result", {}).get("passed", False),
                )

            self.logger.info("dependency_update_complete", status=result.get("status"))
            return result
