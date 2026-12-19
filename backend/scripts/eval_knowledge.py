"""Evaluate the caller-facing reply path against golden questions.

Run against a seeded database (does not run in unit-test CI):

    backend\\venv\\Scripts\\python.exe backend\\scripts\\eval_knowledge.py
    backend\\venv\\Scripts\\python.exe backend\\scripts\\eval_knowledge.py --fail-on-miss
    backend\\venv\\Scripts\\python.exe backend\\scripts\\eval_knowledge.py --legacy

By default each question goes through the same ``chat_store.answer_message``
path a WhatsApp message takes (welcome, rules, structured lookup, RAG, LLM,
fallback chain), so the score reflects what a student actually receives.
``--legacy`` keeps the earlier structured+``_synthesize`` check for comparison.
Timeouts (the reply is the generic fallback after at least half the RAG budget)
are reported separately from wrong answers.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.services import chat_store, rag_service, retrieval, structured_info  # noqa: E402

DEFAULT_EVAL_PHONE = "+232760000000"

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
    ("What programmes does the university offer?", ["Information Technology"]),
    ("Who can I contact for support?", ["support", "email", "phone"]),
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


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def _caller_answer(phone: str, question: str) -> tuple[str, str]:
    result = chat_store.answer_message(phone, question)
    return (result.get("reply") or ""), str(result.get("routing") or "")


def _legacy_answer(db, question: str, top_k: int) -> tuple[str, str]:
    chunks = retrieval.search(
        db,
        question,
        top_k=top_k,
        min_score=float(settings.RAG_MIN_SCORE),
    )
    structured = structured_info.answer(db, question)
    synthesized = rag_service._synthesize(question, chunks) if chunks else None
    answer = structured or synthesized or ""
    if structured and synthesized:
        source = "structured+synthesized"
    elif structured:
        source = "structured"
    elif synthesized:
        source = "synthesized"
    else:
        source = "none"
    return answer, source


def _classify(answer: str, tokens: list[str], elapsed: float) -> tuple[str, list[str]]:
    lowered = answer.lower()
    missing = [token for token in tokens if token.lower() not in lowered]
    if not missing:
        return "PASS", []
    fallback = (
        "couldn't find that" in answer.lower()
        or "could not find" in answer.lower()
        or rag_service.FALLBACK_TEXT in answer
    )
    if fallback and elapsed >= max(0.5, float(settings.RAG_TIMEOUT_SECONDS) * 0.5):
        return "TIMEOUT", missing
    return "FAIL", missing


def evaluate(top_k: int, via_caller: bool = True, phone: str = DEFAULT_EVAL_PHONE) -> int:
    if SessionLocal is None:
        print("Database is not configured (set DATABASE_URL).")
        return 2

    retrieval.clear_cache()
    db = SessionLocal()
    misses = 0
    timeouts = 0
    timings: list[float] = []
    cold_ms: float | None = None
    effective_top_k = max(top_k, rag_service.MIN_TOP_K)
    try:
        _warm_up(db)
        if via_caller:
            # First contact returns the welcome text; prime it before scoring.
            chat_store.answer_message(phone, "hello")
        for index, (question, tokens) in enumerate(GOLDEN_QUESTIONS):
            started = time.perf_counter()
            if via_caller:
                answer, source = _caller_answer(phone, question)
            else:
                answer, source = _legacy_answer(db, question, effective_top_k)
            elapsed = time.perf_counter() - started
            timings.append(elapsed)
            if index == 0:
                cold_ms = elapsed * 1000.0
            status, missing = _classify(answer, tokens, elapsed)
            if status == "TIMEOUT":
                timeouts += 1
            elif status == "FAIL":
                misses += 1
            latency = f"{elapsed * 1000.0:.0f}ms"
            if status != "PASS":
                print(f"{status}  {question}  ({latency}; source: {source})")
                print(f"        missing: {', '.join(missing)}")
            else:
                print(f"PASS  {question}  ({latency}; source: {source})")
    finally:
        db.close()

    passed = len(GOLDEN_QUESTIONS) - misses - timeouts
    print(
        f"\n{passed}/{len(GOLDEN_QUESTIONS)} passed, "
        f"{timeouts} timeout(s), {misses} miss(es)"
    )
    if timings:
        warm = timings[1:] or timings
        print(
            f"latency: first={cold_ms:.0f}ms  "
            f"warm p50={_percentile(warm, 0.5) * 1000.0:.0f}ms  "
            f"warm p95={_percentile(warm, 0.95) * 1000.0:.0f}ms"
        )
    return 1 if (misses or timeouts) else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--fail-on-miss", action="store_true")
    parser.add_argument(
        "--legacy",
        action="store_true",
        help="evaluate structured+_synthesize directly instead of answer_message",
    )
    parser.add_argument(
        "--phone",
        default=os.environ.get("EVAL_PHONE", DEFAULT_EVAL_PHONE),
        help="sender number used for the caller-facing path",
    )
    args = parser.parse_args()

    code = evaluate(args.top_k, via_caller=not args.legacy, phone=args.phone)
    if code == 1 and not args.fail_on_miss:
        code = 0
    raise SystemExit(code)


if __name__ == "__main__":
    main()
