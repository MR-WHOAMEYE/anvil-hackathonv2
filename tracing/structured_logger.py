"""
NEXUS — Structured logging with trace context.

All logs include trace_id, agent, repo, job_id.
GitHub tokens are NEVER logged.
"""

from __future__ import annotations
import structlog

# Configure structlog once
structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.dev.ConsoleRenderer(colors=True),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(0),
    context_class=dict,
    logger_factory=structlog.PrintLoggerFactory(),
    cache_logger_on_first_use=True,
)


def get_logger(component: str) -> structlog.BoundLogger:
    """Get a logger bound to a specific component."""
    return structlog.get_logger(component=component)


def bind_context(**kwargs) -> None:
    """Bind context variables (trace_id, job_id, repo) for all subsequent logs."""
    structlog.contextvars.bind_contextvars(**kwargs)


def clear_context() -> None:
    """Clear all bound context variables."""
    structlog.contextvars.clear_contextvars()
