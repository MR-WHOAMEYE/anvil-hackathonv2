"""
NEXUS Autonomous Engineer — Centralised configuration.

All settings loaded from environment / .env via pydantic-settings.
NO defaults for secrets — the app will refuse to start without them.
"""

from __future__ import annotations

from pathlib import Path
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    """Single source of truth for every configurable knob."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Database ────────────────────────────────────────────
    database_url: str
    redis_url: str = "redis://localhost:6379/0"

    # ── GitHub OAuth ────────────────────────────────────────
    github_client_id: str
    github_client_secret: str
    github_callback_url: str = "http://localhost:8000/auth/github/callback"

    # ── LLM + Embeddings — NVIDIA API (OpenAI-compatible) ──
    nvidia_api_key: str
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_llm_model: str = "openai/gpt-oss-120b"
    nvidia_embed_model: str = "nvidia/nv-embed-v1"

    # ── Search ──────────────────────────────────────────────
    tavily_api_key: str

    # ── Pinecone ────────────────────────────────────────────
    pinecone_api_key: str
    pinecone_index_name: str = "nexus-fix-patterns"
    pinecone_environment: str = "us-east-1"

    # ── Temporal ────────────────────────────────────────────
    temporal_host: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "nexus-tasks"

    # ── Slack ───────────────────────────────────────────────
    slack_bot_token: str = ""

    # ── Omium ───────────────────────────────────────────────
    omium_api_key: str = ""
    omium_project: str = "nexus-autonomous-engineer"

    # ── App Secrets ─────────────────────────────────────────
    secret_key: str
    encryption_key: str  # Fernet key for GitHub token encryption
    app_url: str = "http://localhost:8000"

    # ── Rate Limiting ───────────────────────────────────────
    rate_limit_per_minute: int = 60

    # ── Derived helpers ─────────────────────────────────────
    @property
    def async_database_url(self) -> str:
        """Convert sync postgres URL to async (asyncpg)."""
        return self.database_url.replace("postgresql://", "postgresql+asyncpg://")


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton."""
    return Settings()  # type: ignore[call-arg]
