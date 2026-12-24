"""Background worker that drains the durable ``jobs`` queue.

One daemon thread runs per process. Claims use ``FOR UPDATE SKIP LOCKED`` so
Render instances and threads never process the same job. A failed job is
retried with exponential backoff up to its ``max_attempts`` and then parked as
``failed`` instead of disappearing.
"""

from __future__ import annotations

import logging
import os
import socket
import threading

from app.config import settings
from app.services import job_queue

logger = logging.getLogger(__name__)


def _failure_summary(exc: Exception) -> str:
    summary = getattr(exc, "summary", None)
    if isinstance(summary, str) and summary:
        return summary
    return str(exc)


def dispatch_job(kind: str, payload: dict | None) -> None:
    """Route one claimed job to the existing WhatsApp handlers."""
    from app.routers import webhook

    if kind != job_queue.KIND_WHATSAPP_MESSAGE:
        raise ValueError(f"Unknown job kind: {kind}")

    data = payload or {}
    message_id = str(data.get("message_id") or "")
    from_number = str(data.get("from_number") or "")
    message_type = str(data.get("message_type") or "text")

    # Show the read receipt and typing indicator before the slow work starts.
    if message_type in ("text", "audio", "image", "sticker", "location", "interactive"):
        try:
            webhook.whatsapp_service.mark_read_with_typing(message_id)
        except Exception:  # noqa: BLE001 - a typing indicator must never fail a job
            logger.debug("Typing indicator failed for %s", message_id, exc_info=True)

    if message_type == "text":
        webhook._process_text(from_number, str(data.get("text") or ""), message_id)
    elif message_type == "audio":
        webhook._process_audio(
            from_number, str(data.get("media_id") or ""), message_id
        )
    elif message_type in ("image", "sticker"):
        webhook._process_image(
            from_number,
            str(data.get("media_id") or ""),
            str(data.get("caption") or ""),
            str(data.get("mime_hint") or ""),
            message_id,
        )
    elif message_type == "location":
        webhook._process_location(from_number, data.get("location") or {}, message_id)
    elif message_type == "interactive":
        webhook._process_text(from_number, str(data.get("text") or ""), message_id)
    else:
        webhook._process_unsupported(from_number, message_type, message_id)


class JobWorker:
    """Poll the queue in a daemon thread and dispatch claimed jobs."""

    def __init__(self, runner=dispatch_job, worker_id: str | None = None,
                 poll_seconds: float | None = None) -> None:
        self._runner = runner
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"
        self.poll_seconds = (
            poll_seconds
            if poll_seconds is not None
            else max(float(getattr(settings, "JOB_WORKER_POLL_SECONDS", 1.0)), 0.05)
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        try:
            recovered = job_queue.recover_stale()
            if recovered:
                logger.info("Recovered %d stale job(s) on startup", recovered)
        except Exception:  # noqa: BLE001 - recovery is best effort
            logger.exception("Stale job recovery failed")
        self._thread = threading.Thread(
            target=self._loop, name="job-worker", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                processed = self.run_once()
            except Exception:  # noqa: BLE001 - one bad tick must not kill the worker
                logger.exception("Job worker loop error")
                processed = False
            if not processed:
                self._stop.wait(self.poll_seconds)

    def run_once(self) -> bool:
        job = job_queue.claim_next(self.worker_id)
        if job is None:
            return False
        job_id = job["id"]
        kind = job["kind"]
        try:
            self._runner(kind, job.get("payload") or {})
        except Exception as exc:  # noqa: BLE001 - recorded, retried with backoff
            logger.exception("Job %s (%s) failed", job_id, kind)
            job_queue.mark_failed(
                job_id,
                _failure_summary(exc),
                job.get("attempts", 1),
                job.get("max_attempts", 1),
            )
        else:
            job_queue.mark_done(job_id)
        return True


_worker: JobWorker | None = None


def start_worker(runner=dispatch_job) -> JobWorker | None:
    """Start the process-wide worker when a database and the feature are on."""
    global _worker
    if not getattr(settings, "JOB_WORKER_ENABLED", True):
        return None
    if not job_queue.database_available():
        return None
    if _worker is not None:
        return _worker
    _worker = JobWorker(runner)
    _worker.start()
    logger.info("Job worker started as %s", _worker.worker_id)
    return _worker


def stop_worker() -> None:
    global _worker
    worker = _worker
    _worker = None
    if worker is not None:
        worker.stop()
        logger.info("Job worker stopped")
