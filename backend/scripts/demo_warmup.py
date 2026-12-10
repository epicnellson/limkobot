"""Warm the database pool and the hot retrieval paths before a demo.

The first Supabase pooler connection can take many seconds; once a pooled
connection is warm, steady-state queries are sub-second. Run this a few minutes
before demonstrating:

    backend\\venv\\Scripts\\python.exe backend\\scripts\\demo_warmup.py
    backend\\venv\\Scripts\\python.exe backend\\scripts\\demo_warmup.py --attempts 5

If the pooler is slow, raise the connect budget for the warm-up only:

    set DB_CONNECT_TIMEOUT_SECONDS=15   (Windows cmd)
    $env:DB_CONNECT_TIMEOUT_SECONDS="15" (PowerShell)

Read-only: it only issues SELECTs through retrieval and structured lookups.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal, engine  # noqa: E402
from app.services import rag_service, retrieval, structured_info  # noqa: E402

QUESTIONS = [
    "What is the application form fee?",
    "What is the tuition fee?",
    "What is the deadline for 2026/2027 applications?",
    "Where is the campus located?",
    "What is the phone number for enquiries?",
    "Do you offer a Diploma in Banking and Finance?",
    "What departments are available?",
    "How do I pay the application fee?",
]


def sanitized_host() -> str:
    parsed = urlparse(settings.DATABASE_URL.replace("+psycopg", ""))
    return f"{parsed.hostname}:{parsed.port} ssl={parsed.query or 'default'}"


def warm_once() -> bool:
    if engine is None:
        print("DATABASE_URL is not configured; nothing to warm.")
        return False
    started = time.perf_counter()
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    print(f"pool connect: {round((time.perf_counter() - started) * 1000, 1)} ms")

    db = SessionLocal()
    try:
        for question in QUESTIONS:
            started = time.perf_counter()
            answer = structured_info.answer(db, question)
            if answer is None:
                answer = rag_service.try_answer(question, db=db)
            kind = "structured" if answer else "rag/fallback"
            print(f"{round((time.perf_counter() - started) * 1000, 1):>7} ms  {kind:<14} {question}")
            if answer is None:
                retrieval.search(db, question)
    finally:
        db.close()
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempts", type=int, default=3, help="connection attempts")
    parser.add_argument("--delay", type=float, default=5.0, help="seconds between attempts")
    args = parser.parse_args()

    print(f"database: {sanitized_host()}")
    for attempt in range(1, max(1, args.attempts) + 1):
        try:
            warm_once()
            print("Warm-up OK.")
            return 0
        except Exception as exc:  # noqa: BLE001 - a flaky pooler is the point
            print(f"attempt {attempt} failed: {type(exc).__name__}: {str(exc).splitlines()[0][:120]}")
            if attempt < args.attempts:
                time.sleep(max(0.0, args.delay))
    print("Warm-up failed: the database did not accept a connection.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
