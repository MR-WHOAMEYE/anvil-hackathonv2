"""
NEXUS — Bug Fix Agent.

Orchestrates the bug_fix_graph LangGraph to diagnose and fix bugs.
"""

from __future__ import annotations
from nexus.agents.base_agent import BaseAgent
from nexus.graph.bug_fix_graph import build_bug_fix_graph
from nexus.tracing.omium_client import OmiumSpan


class BugFixAgent(BaseAgent):
    def __init__(self, job_id: str, repo_name: str):
        super().__init__("bug_fix_agent", job_id, repo_name)
        self.graph = build_bug_fix_graph()

    async def run(self, context: dict) -> dict:
        with OmiumSpan("bug_fix_agent_run", {"job_id": self.job_id, "repo": self.repo_name}):
            self.logger.info("bug_fix_start", context_keys=list(context.keys()))

            # Find similar past fixes
            similar = self.find_similar_patterns(
                issue_type="bug_fix",
                language=context.get("language", "python"),
                description=context.get("issue_title", ""),
            )
            self.logger.info("similar_patterns_found", count=len(similar))

            initial_state = {
                "repo_name": self.repo_name,
                "default_branch": context.get("default_branch", "main"),
                "github_token": context["github_token"],
                "issue_title": context.get("issue_title", "Bug fix"),
                "issue_body": context.get("issue_body", ""),
                "language": context.get("language", "python"),
                "similar_patterns": similar,
            }

            result = await self.graph.ainvoke(initial_state)

            # Store result in Pinecone memory
            if result.get("status") == "pr_opened":
                self.store_result(
                    issue_type="bug_fix",
                    language=context.get("language", "python"),
                    fix_description=result.get("diagnosis", ""),
                    confidence=result.get("confidence", 0),
                    sandbox_passed=result.get("sandbox_result", {}).get("passed", False),
                )
            elif result.get("status") == "failed":
                self.store_failure(
                    issue_type="bug_fix",
                    language=context.get("language", "python"),
                    description=result.get("error", "unknown"),
                )

            self.logger.info("bug_fix_complete", status=result.get("status"))
            return result
