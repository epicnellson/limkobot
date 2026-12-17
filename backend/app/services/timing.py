"""Lightweight stage timers for the inbound message pipeline.

Every stage logs ``timing stage=<name> ms=<elapsed> message_id=<id>`` so slow
paths (cold start, database, retrieval, LLM, WhatsApp send) can be measured
from Render logs without a profiler. ``LOG_LEVEL`` defaults to INFO.
"""

import contextvars
import logging
import time
from contextlib import contextmanager

logger = logging.getLogger(__name__)

PROCESS_STARTED_AT = time.time()

_message_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "timing_message_id", default="-"
)
_query_count: contextvars.ContextVar[int | None] = contextvars.ContextVar(
    "timing_query_count", default=None
)


def seconds_since_start() -> float:
    """Seconds since this process imported the app (a cold start resets it)."""
    return time.time() - PROCESS_STARTED_AT


def set_message_id(message_id: str | None) -> None:
    _message_id.set((message_id or "").strip() or "-")


def current_message_id() -> str:
    return _message_id.get()


@contextmanager
def timed(stage: str, **fields):
    """Log how long a stage took, tagged with the current message id."""
    started = time.perf_counter()
    try:
        yield
    finally:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        extra = "".join(f" {key}={value}" for key, value in fields.items())
        logger.info(
            "timing stage=%s ms=%.1f message_id=%s%s",
            stage,
            elapsed_ms,
            current_message_id(),
            extra,
        )


def start_query_count() -> contextvars.Token:
    """Begin counting SQL statements for the current context."""
    return _query_count.set(0)


def finish_query_count(token: contextvars.Token) -> int:
    """Stop counting and return how many statements ran in the context."""
    count = _query_count.get() or 0
    _query_count.reset(token)
    return count


def record_query() -> None:
    """Called by the SQLAlchemy hook; a no-op unless counting is active."""
    count = _query_count.get()
    if count is not None:
        _query_count.set(count + 1)
