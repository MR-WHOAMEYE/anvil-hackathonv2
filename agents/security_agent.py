"""
NEXUS — Security Agent.

Orchestrates the security_graph LangGraph for CVE patching.
"""

from __future__ import annotations
from nexus.agents.base_agent import BaseAgent
from nexus.graph.security_graph import build_security_graph
from nexus.tracing.omium_client import OmiumSpan


class SecurityAgent(BaseAgent):
    def __init__(self, job_id: str, repo_name: str):
        super().__init__("security_agent", job_id, repo_name)
        self.graph = build_security_graph()

    async def run(self, context: dict) -> dict:
        with OmiumSpan("security_agent_run", {"job_id": self.job_id, "repo": self.repo_name}):
            self.logger.info("security_scan_start")
            initial_state = {
                "repo_name": self.repo_name,
                "default_branch": context.get("default_branch", "main"),
                "github_token": context["github_token"],
                "language": context.get("language", "python"),
            }
            result = await self.graph.ainvoke(initial_state)

            if result.get("status") == "pr_opened":
                self.store_result(
                    issue_type="security", language=context.get("language", "python"),
                    fix_description=f"Security patch - severity: {result.get('severity', 'unknown')}",
                    confidence=0.85, sandbox_passed=result.get("sandbox_result", {}).get("passed", False),
                )

            self.logger.info("security_scan_complete", status=result.get("status"))
            return result
