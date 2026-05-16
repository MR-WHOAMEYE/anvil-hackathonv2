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
        # ── Auto-instrument LangGraph so every node (scan, research,
        #    patch, sandbox, report across Security / Fix / Dependency
        #    graphs) appears as a named agent in the Omium Workflow view
        #    with full Replay, Input/Output, and state-diff support.
        try:
            omium.instrument_langgraph()
            logger.info("omium_langgraph_instrumented")
        except Exception as e:
            logger.warning("omium_langgraph_instrument_failed", error=str(e))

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


# ── LLM call logger ────────────────────────────────────────────────────────

def log_llm_call(
    span_name: str,
    model: str,
    prompt: str,
    response: str,
    token_usage: dict | None = None,
) -> None:
    """Record an LLM request/response pair in Omium (Replay tab).

    Falls back to structlog if Omium is not available.
    """
    token_usage = token_usage or {}
    if _omium_initialized:
        try:
            import omium
            # omium.generation captures input/output for the Replay viewer
            with omium.generation(span_name) as gen:
                gen.input = prompt
                gen.output = response
                gen.model = model
                if token_usage:
                    gen.usage = token_usage
            return
        except Exception:
            pass
    # Fallback
    logger.info(
        "llm_call",
        span=span_name,
        model=model,
        prompt_chars=len(prompt),
        response_chars=len(response),
        **token_usage,
    )


# ── Diff logger ─────────────────────────────────────────────────────────────

def log_diff(
    file_path: str,
    before: str,
    after: str,
    span_name: str = "patch",
) -> None:
    """Record a before/after file diff in Omium (Replay diff view).

    Falls back to a unified-diff structlog entry if Omium is unavailable.
    """
    import difflib
    unified = "\n".join(
        difflib.unified_diff(
            before.splitlines(),
            after.splitlines(),
            fromfile=f"a/{file_path}",
            tofile=f"b/{file_path}",
            lineterm="",
        )
    )
    if _omium_initialized:
        try:
            import omium
            with omium.span(f"{span_name}.diff") as s:
                s.set_attribute("file", file_path)
                s.set_attribute("diff", unified[:8000])
                s.set_attribute("lines_added",
                                sum(1 for l in unified.splitlines() if l.startswith("+")))
                s.set_attribute("lines_removed",
                                sum(1 for l in unified.splitlines() if l.startswith("-")))
            return
        except Exception:
            pass
    logger.info(
        "patch_diff",
        span=span_name,
        file=file_path,
        diff_lines=len(unified.splitlines()),
        diff_preview=unified[:500],
    )
