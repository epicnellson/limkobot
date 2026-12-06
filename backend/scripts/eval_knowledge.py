"""Evaluate knowledge-base retrieval against a set of golden questions.

Run against a seeded database (does not run in unit-test CI):

    backend\\venv\\Scripts\\python.exe backend\\scripts\\eval_knowledge.py
    backend\\venv\\Scripts\\python.exe backend\\scripts\\eval_knowledge.py --fail-on-miss
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.database import SessionLocal  # noqa: E402
from app.services import retrieval  # noqa: E402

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


def evaluate(top_k: int) -> int:
    if SessionLocal is None:
        print("Database is not configured (set DATABASE_URL).")
        return 2

    retrieval.clear_cache()
    db = SessionLocal()
    misses = 0
    try:
        for question, tokens in GOLDEN_QUESTIONS:
            chunks = retrieval.search(db, question, top_k=top_k)
            joined = "\n".join(chunk.content for chunk in chunks)
            top = chunks[0].title if chunks else "<no match>"
            missing = [token for token in tokens if token not in joined]
            if missing:
                misses += 1
                print(f"FAIL  {question}")
                print(f"      top: {top}")
                print(f"      missing: {', '.join(missing)}")
            else:
                print(f"PASS  {question}  (top: {top})")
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
