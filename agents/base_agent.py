"""
NEXUS — Base Agent class.

Provides Omium tracing, Pinecone memory, structured logging.
All agents inherit from this.
"""

from __future__ import annotations
from abc import ABC, abstractmethod
from openai import OpenAI
from nexus.config import get_settings
from nexus.memory.pattern_index import PatternIndex
from nexus.tracing.omium_client import OmiumSpan
from nexus.tracing.structured_logger import get_logger, bind_context


class BaseAgent(ABC):
    """Base class for all NEXUS autonomous agents."""

    def __init__(self, agent_name: str, job_id: str, repo_name: str):
        self.agent_name = agent_name
        self.job_id = job_id
        self.repo_name = repo_name
        self.settings = get_settings()
        self.logger = get_logger(agent_name)

        # NVIDIA OpenAI-compatible LLM client
        self.llm = OpenAI(
            base_url=self.settings.nvidia_base_url,
            api_key=self.settings.nvidia_api_key,
        )
        self.model = self.settings.nvidia_llm_model

        self.pattern_index = PatternIndex()
        bind_context(agent=agent_name, job_id=job_id, repo=repo_name)
        self.logger.info("agent_initialized", model=self.model)


    def find_similar_patterns(self, issue_type: str, language: str,
                              description: str) -> list[dict]:
        """Query Pinecone for similar past fixes."""
        try:
            return self.pattern_index.find_similar(issue_type, language, description)
        except Exception as e:
            self.logger.warning("pattern_lookup_failed", error=str(e))
            return []

    def store_result(self, issue_type: str, language: str,
                     fix_description: str, confidence: float,
                     sandbox_passed: bool) -> None:
        """Store fix result in Pinecone memory."""
        try:
            self.pattern_index.store_fix(
                job_id=self.job_id, repo_name=self.repo_name,
                issue_type=issue_type, language=language,
                fix_description=fix_description, confidence=confidence,
                sandbox_passed=sandbox_passed,
            )
        except Exception as e:
            self.logger.warning("pattern_store_failed", error=str(e))

    def store_failure(self, issue_type: str, language: str, description: str) -> None:
        """Store failure pattern in Pinecone (learn from mistakes)."""
        try:
            self.pattern_index.store_failure(
                job_id=self.job_id, repo_name=self.repo_name,
                issue_type=issue_type, language=language, description=description,
            )
        except Exception as e:
            self.logger.warning("failure_store_failed", error=str(e))

    @abstractmethod
    async def run(self, context: dict) -> dict:
        """Execute the agent's workflow. Must be implemented by subclasses."""
        ...
