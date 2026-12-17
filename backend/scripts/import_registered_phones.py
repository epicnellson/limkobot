"""Import registrar student IDs and phone numbers into ``students.registered_phone``.

Dry-run is the default so staff can review the plan before applying changes.

Usage (from the repo root):

    backend\\venv\\Scripts\\python.exe backend\\scripts\\import_registered_phones.py \\
        --file roster.csv --dry-run
    backend\\venv\\Scripts\\python.exe backend\\scripts\\import_registered_phones.py \\
        --file roster.csv --apply

Use ``--id-column`` and ``--phone-column`` when the CSV headers are unusual.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.bootstrap import ensure_schema_migrations  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.services import identity_import  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", required=True)
    parser.add_argument("--dry-run", action="store_true", default=True)
    parser.add_argument("--apply", action="store_true", default=False)
    parser.add_argument("--id-column", default=None)
    parser.add_argument("--phone-column", default=None)
    parser.add_argument("--name-column", default=None)
    parser.add_argument("--json", action="store_true", default=False)
    args = parser.parse_args(argv)

    path = Path(args.file)
    if not path.is_file():
        print(f"Roster file not found: {path}")
        return 1

    if engine is None or SessionLocal is None:
        print("DATABASE_URL is not configured; cannot import registered phones.")
        return 1

    content = path.read_bytes()
    mapping = {
        "id": args.id_column,
        "phone": args.phone_column,
        "name": args.name_column,
    }
    dry_run = not args.apply

    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations()

    with SessionLocal() as db:
        try:
            report = identity_import.run_import(
                db,
                content,
                dry_run=dry_run,
                filename=path.name,
                mapping=mapping,
            )
        except identity_import.ImportFormatError as exc:
            print(f"Import failed: {exc}")
            return 1
        except Exception as exc:  # noqa: BLE001 - report and leave DB untouched
            db.rollback()
            print(f"Import failed: {exc}")
            return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        mode = "DRY RUN" if report["dry_run"] else "APPLIED"
        print(f"[{mode}] {report['filename']}: {report['total_rows']} rows")
        print(
            "  updated={updated} created={created} unchanged={unchanged} "
            "skipped={skipped} conflicts={conflicts}".format(**report)
        )
        print(f"  columns: {report['mapping']}")
        for row in report["rows"]:
            reason = row.get("reason") or ",".join(row.get("fields") or []) or ""
            print(
                f"  line {row['line']}: {row['action']} "
                f"{row['student_id']} {row['phone']} {reason}".rstrip()
            )
        if report["truncated"]:
            print(f"  (showing first {len(report['rows'])} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
