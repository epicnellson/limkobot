"""Load the bundled timetable snapshot into the ``timetable_slots`` table.

Idempotent: each programme's rows are replaced with the snapshot contents, so
re-running after a data update never duplicates slots. Passing ``--academic-year``
keeps earlier versions as inactive history and makes the new import the active
one. Programme aliases are harvested from the uploaded Academics documents.

Usage (from the repo root):

    backend\\venv\\Scripts\\python.exe backend\\scripts\\import_timetables.py
    backend\\venv\\Scripts\\python.exe backend\\scripts\\import_timetables.py \\
        --academic-year 2025/2026 --effective-from 2025-09-01
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.bootstrap import ensure_schema_migrations  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.models import TimetableSlot  # noqa: E402
from app.services.programme_aliases import ensure_aliases  # noqa: E402

DATA_PATH = ROOT / "app" / "data" / "timetables.json"

DAY_ORDER = {
    "Monday": 0,
    "Tuesday": 1,
    "Wednesday": 2,
    "Thursday": 3,
    "Friday": 4,
    "Saturday": 5,
}
TIME_ORDER = {
    "8:30-11:30": 0,
    "11:30-14:30": 1,
    "14:30-17:30": 2,
    "17:30-20:30": 3,
}


def _time_order(value: str) -> int:
    return TIME_ORDER.get((value or "").replace(" ", ""), 9)


def load_snapshot() -> list[dict]:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def import_timetables(
    db, academic_year: str | None = None, effective_from: date | None = None
) -> tuple[int, int]:
    timetables = load_snapshot()
    if academic_year and effective_from is None:
        effective_from = date.today()

    programmes = 0
    slots = 0
    for timetable in timetables:
        programme = (timetable.get("programme") or "").strip()
        if not programme:
            continue
        programmes += 1

        query = db.query(TimetableSlot).filter(
            TimetableSlot.programme == programme
        )
        if academic_year:
            db.query(TimetableSlot).filter(
                TimetableSlot.programme == programme
            ).update({TimetableSlot.is_active: False}, synchronize_session=False)
            query = query.filter(TimetableSlot.academic_year == academic_year)
        query.delete(synchronize_session=False)

        rows = []
        for slot in timetable.get("slots", []):
            day = (slot.get("day") or "").strip()
            time = (slot.get("time") or "").strip()
            if not day or not time:
                continue
            rows.append(
                TimetableSlot(
                    programme=programme[:80],
                    semester=(timetable.get("semester") or None),
                    day=day[:12],
                    day_order=DAY_ORDER.get(day, 9),
                    time=time[:20],
                    time_order=_time_order(time),
                    course_code=(slot.get("course_code") or None),
                    course_name=(slot.get("course_name") or None),
                    room=(slot.get("room") or None),
                    lecturer=(slot.get("lecturer") or None),
                    raw=(slot.get("raw") or None),
                    source_file=(timetable.get("file") or None),
                    academic_year=(academic_year or None),
                    effective_from=effective_from,
                    is_active=True,
                )
            )
        db.add_all(rows)
        slots += len(rows)
    return programmes, slots


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--academic-year", default=None)
    parser.add_argument("--effective-from", default=None)
    args = parser.parse_args(argv)

    effective_from = None
    if args.effective_from:
        try:
            effective_from = date.fromisoformat(args.effective_from)
        except ValueError:
            print(f"Invalid --effective-from date: {args.effective_from}")
            return 1

    if engine is None or SessionLocal is None:
        print("DATABASE_URL is not configured; cannot import timetables.")
        return 1

    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations()

    with SessionLocal() as db:
        try:
            programmes, slots = import_timetables(
                db, args.academic_year, effective_from
            )
            aliases = ensure_aliases(db)
            db.commit()
        except Exception as exc:  # noqa: BLE001 - report and leave DB untouched
            db.rollback()
            print(f"Timetable import failed: {exc}")
            return 1

    print(
        f"Imported {slots} slots for {programmes} programmes from "
        f"{DATA_PATH.name} and {aliases} programme aliases."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
