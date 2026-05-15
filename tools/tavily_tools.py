"""
NEXUS — Real Tavily search tools.

Uses the Tavily API to search for CVEs, fix patterns, changelogs.
Every call hits the real Tavily API. Zero mocks.
"""

from __future__ import annotations

from tavily import TavilyClient

from nexus.config import get_settings
from nexus.tracing.structured_logger import get_logger

logger = get_logger("tavily_tools")


class TavilyTools:
    """Real Tavily search wrapper for NEXUS agents."""

    def __init__(self):
        settings = get_settings()
        self.client = TavilyClient(api_key=settings.tavily_api_key)

    def search_cve(self, package: str, version: str) -> list[dict]:
        """
        Search for known CVEs affecting a specific package version.
        Returns real search results from the web.
        """
        query = f"{package} {version} CVE vulnerability security advisory"
        logger.info("tavily_search_cve", package=package, version=version, query=query)

        results = self.client.search(
            query=query,
            search_depth="advanced",
            max_results=10,
            include_answer=True,
        )

        return {
            "answer": results.get("answer", ""),
            "results": [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "content": r.get("content", ""),
                    "score": r.get("score", 0),
                }
                for r in results.get("results", [])
            ],
        }

    def search_fix(self, error_message: str, language: str) -> dict:
        """
        Search for fixes related to a specific error message.
        Returns real web results with code examples.
        """
        query = f"{language} fix for: {error_message}"
        logger.info("tavily_search_fix", language=language, query=query[:100])

        results = self.client.search(
            query=query,
            search_depth="advanced",
            max_results=8,
            include_answer=True,
        )

        return {
            "answer": results.get("answer", ""),
            "results": [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "content": r.get("content", ""),
                    "score": r.get("score", 0),
                }
                for r in results.get("results", [])
            ],
        }

    def search_changelog(self, package: str, old_version: str, new_version: str) -> dict:
        """
        Search for changelog / breaking changes between two versions.
        """
        query = f"{package} changelog {old_version} to {new_version} breaking changes migration"
        logger.info("tavily_search_changelog", package=package, old=old_version, new=new_version)

        results = self.client.search(
            query=query,
            search_depth="advanced",
            max_results=8,
            include_answer=True,
        )

        return {
            "answer": results.get("answer", ""),
            "results": [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "content": r.get("content", ""),
                    "score": r.get("score", 0),
                }
                for r in results.get("results", [])
            ],
        }

    def general_search(self, query: str, max_results: int = 5) -> dict:
        """Generic search for any query."""
        logger.info("tavily_general_search", query=query[:100])
        results = self.client.search(
            query=query,
            search_depth="basic",
            max_results=max_results,
            include_answer=True,
        )
        return {
            "answer": results.get("answer", ""),
            "results": [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "content": r.get("content", ""),
                }
                for r in results.get("results", [])
            ],
        }
