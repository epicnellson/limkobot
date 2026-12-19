"""Staff CSV import for per-student finance records (Part B1)."""

from __future__ import annotations

import codecs
import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.models import FinanceRecord
from app.services import identity_import

MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000

_ALIASES = {
    "student_id": identity_import._ID_ALIASES,
    "full_name": identity_import._NAME_ALIASES,
    "registered_phone": identity_import._PHONE_ALIASES,
    "programme": ("programme", "program", "course"),
    "level": ("level", "year", "class"),
    "semester": ("semester", "sem"),
    "amount_due": ("amount due", "amount_due", "due", "total due", "balance"),
    "amount_paid": ("amount paid", "amount_paid", "paid", "total paid"),
    "currency": ("currency", "curr"),
    "last_payment_date": (
        "last payment date",
        "last_payment_date",
        "last payment",
        "date paid",
    ),
}
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%b %d %Y")


class ImportFormatError(ValueError):
    """The uploaded finance file cannot be parsed."""


def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _decode(content: bytes) -> str:
    if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return content.decode("utf-16")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _detect_delimiter(text: str) -> str:
    sample = "\n".join(text.splitlines()[:5])
    counts = {delimiter: sample.count(delimiter) for delimiter in (";", "\t", ",")}
    best = max(counts, key=counts.get)
    return best if counts[best] else ","


def _column(headers: list[str], field: str) -> int | None:
    normalised = {_key(header): index for index, header in enumerate(headers)}
    for alias in _ALIASES[field]:
        target = _key(alias)
        if target in normalised:
            return normalised[target]
    for alias in sorted(_ALIASES[field], key=len, reverse=True):
        target = _key(alias)
        if len(target) < 4:
            continue
        for header_key, index in normalised.items():
            if target in header_key:
                return index
    return None


def _cell(cells: list, index: int | None) -> str:
    if index is None or index >= len(cells):
        return ""
    return " ".join(str(cells[index]).split())


def _amount(value: str) -> Decimal | None:
    if not value:
        return None
    cleaned = re.sub(r"[^0-9.\-]", "", value)
    if not cleaned:
        raise ValueError("not an amount")
    try:
        result = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError("not an amount") from exc
    if result < 0:
        raise ValueError("negative amount")
    return result.quantize(Decimal("0.01"))


def _date(value: str) -> date | None:
    if not value:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError("not a date")


def parse_file(content: bytes) -> tuple[list[dict], list[dict]]:
    if not content:
        raise ImportFormatError("The file is empty.")
    if len(content) > MAX_IMPORT_BYTES:
        raise ImportFormatError("The file is larger than 2 MB.")
    text = _decode(content)
    if not text.strip():
        raise ImportFormatError("The file is empty.")
    delimiter = _detect_delimiter(text)
    table = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    header_index = next(
        (index for index, row in enumerate(table) if any(cell.strip() for cell in row)),
        None,
    )
    if header_index is None:
        raise ImportFormatError("The file is empty.")
    headers = [cell.strip() for cell in table[header_index]]
    columns = {field: _column(headers, field) for field in _ALIASES}
    if columns["student_id"] is None:
        raise ImportFormatError("The file needs a student ID column.")
    data_rows = [
        (offset, cells)
        for offset, cells in enumerate(table[header_index + 1:], start=header_index + 2)
        if any(str(cell).strip() for cell in cells)
    ]
    if len(data_rows) > MAX_ROWS:
        raise ImportFormatError(f"The file has more than {MAX_ROWS} rows.")
    if not data_rows:
        raise ImportFormatError("The file has a header but no finance rows.")

    rows: list[dict] = []
    errors: list[dict] = []
    seen: set[str] = set()
    for line, cells in data_rows:
        student_id = identity_import.normalize_student_id(
            _cell(cells, columns["student_id"])
        )
        if not student_id:
            errors.append({"line": line, "error": "missing or invalid student ID"})
            continue
        if student_id in seen:
            errors.append({"line": line, "error": f"duplicate student ID {student_id}"})
            continue
        phone_raw = _cell(cells, columns["registered_phone"])
        phone = identity_import.normalize_phone(phone_raw) if phone_raw else None
        if phone_raw and not phone:
            errors.append({"line": line, "error": "invalid registered phone"})
            continue
        try:
            amount_due = _amount(_cell(cells, columns["amount_due"]))
            amount_paid = _amount(_cell(cells, columns["amount_paid"]))
            paid_on = _date(_cell(cells, columns["last_payment_date"]))
        except ValueError as exc:
            errors.append({"line": line, "error": str(exc)})
            continue
        seen.add(student_id)
        rows.append(
            {
                "line": line,
                "student_id_number": student_id,
                "registered_phone": phone,
                "full_name": _cell(cells, columns["full_name"])[:150] or None,
                "programme": _cell(cells, columns["programme"])[:150] or None,
                "level": _cell(cells, columns["level"])[:50] or None,
                "semester": _cell(cells, columns["semester"])[:50] or None,
                "amount_due": amount_due,
                "amount_paid": amount_paid,
                "currency": (_cell(cells, columns["currency"])[:8] or "NLE").upper(),
                "last_payment_date": paid_on,
            }
        )
    return rows, errors


def run_import(db, content: bytes, *, dry_run: bool = True) -> dict:
    rows, errors = parse_file(content)
    preview: list[dict] = []
    created = updated = 0
    for row in rows:
        existing = (
            db.query(FinanceRecord)
            .filter(FinanceRecord.student_id_number == row["student_id_number"])
            .first()
        )
        action = "update" if existing is not None else "create"
        if existing is None:
            created += 1
        else:
            updated += 1
        preview.append(
            {
                "line": row["line"],
                "student_id_number": row["student_id_number"],
                "full_name": row["full_name"],
                "action": action,
            }
        )
        if dry_run:
            continue
        if existing is None:
            existing = FinanceRecord(
                student_id_number=row["student_id_number"],
                amount_due=Decimal("0"),
                amount_paid=Decimal("0"),
                currency=row["currency"],
            )
            db.add(existing)
        for field, value in row.items():
            if field in ("line", "student_id_number") or value is None:
                continue
            setattr(existing, field, value)
    if not dry_run:
        db.commit()
    return {
        "dry_run": dry_run,
        "rows": len(rows),
        "created": created,
        "updated": updated,
        "errors": errors,
        "preview": preview,
    }
