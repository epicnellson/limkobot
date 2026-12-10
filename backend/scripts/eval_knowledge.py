"""Evaluate knowledge-base retrieval against a set of golden questions.

Run against a seeded database (does not run in unit-test CI):

    backend\\venv\\Scripts\\python.exe backend\\scripts\\eval_knowledge.py
    backend\\venv\\Scripts\\python.exe backend\\scripts\\eval_knowledge.py --fail-on-miss

For each question the evaluator first asks the deterministic structured lookup
(the same path the bot uses for fee/programme questions) and then the hybrid
retrieval, so the reported score reflects the real answer pipeline.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.services import rag_service, retrieval, structured_info  # noqa: E402

GOLDEN_QUESTIONS: list[tuple[str, list[str]]] = [
    ("How much is the application form?", ["NLE 250"]),
    ("What is the deadline for 2026/2027 applications?", ["October 31, 2026"]),
    ("How much is degree tuition per semester?", ["11,520"]),
    ("How much is diploma tuition per year?", ["19,200"]),
    ("What is the result verification fee?", ["NLE 50"]),
    ("Where is the campus located?", ["Regent Road"]),
    ("What is the phone number for enquiries?", ["79301395"]),
    ("Do you offer a Diploma in Banking and Finance?", ["Banking and Finance"]),
    ("What departments are available?", ["Information Technology", "Business"]),
    ("How do I pay the application fee?", ["Finance Office", "Commerce and Mortgage Bank"]),
]


def _warm_up(db, attempts: int = 4, delay: float = 3.0) -> None:
    """The Supabase pooler occasionally times out; retry a cheap probe first."""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            db.execute(text("SELECT 1"))
            return
        except Exception as exc:  # noqa: BLE001 - report the last failure
            last = exc
            if attempt < attempts - 1:
                time.sleep(delay * (attempt + 1))
    raise RuntimeError(f"database unreachable after {attempts} attempts: {last}")


def evaluate(top_k: int) -> int:
    if SessionLocal is None:
        print("Database is not configured (set DATABASE_URL).")
        return 2

    retrieval.clear_cache()
    db = SessionLocal()
    misses = 0
    effective_top_k = max(top_k, rag_service.MIN_TOP_K)
    try:
        _warm_up(db)
        for question, tokens in GOLDEN_QUESTIONS:
            chunks = retrieval.search(
                db,
                question,
                top_k=effective_top_k,
                min_score=float(settings.RAG_MIN_SCORE),
            )
            structured = structured_info.answer(db, question)
            synthesized = rag_service._synthesize(question, chunks) if chunks else None
            answer = structured or synthesized
            top = chunks[0].title if chunks else "<no match>"
            source = "structured+synthesized" if structured and synthesized else (
                "structured" if structured else (
                    "synthesized" if synthesized else "none"
                )
            )
            missing = [token for token in tokens if token not in (answer or "")]
            if missing:
                misses += 1
                print(f"FAIL  {question}")
                print(f"      source: {source}  top: {top}")
                print(f"      missing: {', '.join(missing)}")
            else:
                print(f"PASS  {question}  ({source}; top: {top})")
    finally:
        db.close()

    print(f"\n{len(GOLDEN_QUESTIONS) - misses}/{len(GOLDEN_QUESTIONS)} passed")
    return 1 if misses else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--fail-on-miss", action="store_true")
    args = parser.parse_args()

    code = evaluate(args.top_k)
    if code == 1 and not args.fail_on_miss:
        code = 0
    raise SystemExit(code)


if __name__ == "__main__":
    main()
