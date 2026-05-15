"""
NEXUS — Real Omium observability client.

Uses the real Omium SDK (pip install omium) for distributed tracing.
Gracefully degrades to structlog if Omium is unavailable.
"""

from __future__ import annotations
import functools
from typing import Any
from nexus.config import get_settings
from nexus.tracing.structured_logger import get_logger

logger = get_logger("omium_client")

_omium_initialized = False


def init_omium() -> None:
    """Initialize Omium tracing. Call once at app startup."""
    global _omium_initialized
    settings = get_settings()
    if not settings.omium_api_key:
        logger.warning("omium_disabled", reason="no_api_key")
        return
    try:
        import omium
        omium.init(
            project=settings.omium_project,
            api_key=settings.omium_api_key,
        )
        _omium_initialized = True
        logger.info("omium_initialized", project=settings.omium_project)
    except Exception as e:
        logger.warning("omium_init_failed", error=str(e))


def trace_function(name: str | None = None):
    """Decorator: wraps a function with an Omium trace (or no-op)."""
    def decorator(func):
        if _omium_initialized:
            try:
                import omium
                return omium.trace(name=name or func.__name__)(func)
            except Exception:
                pass

        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            logger.info("trace_start", name=name or func.__name__)
            result = await func(*args, **kwargs)
            logger.info("trace_end", name=name or func.__name__)
            return result

        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            logger.info("trace_start", name=name or func.__name__)
            result = func(*args, **kwargs)
            logger.info("trace_end", name=name or func.__name__)
            return result

        import asyncio
        return async_wrapper if asyncio.iscoroutinefunction(func) else sync_wrapper
    return decorator


class OmiumSpan:
    """Context manager for manual Omium spans."""

    def __init__(self, name: str, attributes: dict[str, Any] | None = None):
        self.name = name
        self.attributes = attributes or {}
        self._span = None

    def __enter__(self):
        if _omium_initialized:
            try:
                import omium
                self._span = omium.span(self.name)
                self._span.__enter__()
            except Exception:
                pass
        logger.info("span_start", span=self.name, **self.attributes)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._span:
            try:
                self._span.__exit__(exc_type, exc_val, exc_tb)
            except Exception:
                pass
        logger.info("span_end", span=self.name, error=str(exc_val) if exc_val else None)
        return False
