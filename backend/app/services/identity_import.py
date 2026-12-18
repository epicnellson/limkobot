"""Registrar list import for ``students.registered_phone``.

Verification codes are sent to the phone number on file for a student ID.
This module reads a CSV/TSV export from the registrar, normalises numbers to
E.164 (Sierra Leone default), matches existing student rows, reports conflicts
without overwriting another number, and records an audit row when changes are
applied. Dry-run is the default so staff can review the plan first.
"""

from __future__ import annotations

import codecs
import csv
import io
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.models import RegisteredPhoneImport, Student
from app.services import lookup_cache
from app.services.privacy import mask_phone

MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
MAX_REPORT_ROWS = 200

DEFAULT_COUNTRY_CODE = "232"
LOCAL_NUMBER_LENGTH = 8

_ID_ALIASES = (
    "student id",
    "student_id",
    "studentid",
    "id number",
    "id_number",
    "id no",
    "id",
    "registration number",
    "reg number",
    "reg no",
    "reg_number",
    "matric",
    "matric no",
    "matric number",
    "index number",
    "index no",
)
_PHONE_ALIASES = (
    "registered phone",
    "registered_phone",
    "phone number",
    "phone_number",
    "phone",
    "mobile number",
    "mobile",
    "whatsapp number",
    "whatsapp",
    "contact number",
    "telephone",
    "tel",
)
_NAME_ALIASES = ("full name", "full_name", "student name", "student_name", "name")
_PROGRAMME_ALIASES = ("programme", "program", "course", "course of study")
_SEMESTER_ALIASES = ("semester", "sem")


class ImportFormatError(ValueError):
    """The uploaded roster file cannot be parsed as an import."""


_ACTION_COUNTS = {
    "update": "updated",
    "create": "created",
    "unchanged": "unchanged",
    "skip": "skipped",
    "conflict": "conflicts",
}


@dataclass
class ParsedRow:
    line: int
    student_id: str | None
    phone: str | None
    full_name: str | None = None
    programme: str | None = None
    semester: str | None = None


@dataclass
class ParsedFile:
    headers: list[str]
    mapping: dict[str, str | None]
    rows: list[ParsedRow]


def normalize_phone(value) -> str | None:
    """Return a digits-only E.164-style number, or None when unusable."""
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.lower().startswith("tel:"):
        raw = raw[4:].strip()
    if raw.startswith("00"):
        digits = re.sub(r"\D", "", raw[2:])
        return digits if 10 <= len(digits) <= 15 else None

    plus = raw.startswith("+")
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return None

    if not plus and digits.startswith(DEFAULT_COUNTRY_CODE) and len(digits) >= 11:
        return digits if 10 <= len(digits) <= 15 else None
    if digits.startswith("0"):
        if not plus and len(digits) == LOCAL_NUMBER_LENGTH + 1:
            return DEFAULT_COUNTRY_CODE + digits[1:]
        return None
    if not plus and len(digits) == LOCAL_NUMBER_LENGTH:
        return DEFAULT_COUNTRY_CODE + digits
    if plus and 10 <= len(digits) <= 15:
        return digits
    if 10 <= len(digits) <= 15:
        return digits
    return None


def normalize_student_id(value) -> str | None:
    """Strip spreadsheet artefacts (quotes, spaces, hyphenation) from an ID."""
    text = str(value or "").strip().strip("'").strip()
    text = re.sub(r"[\s\-]+", "", text)
    if not text or len(text) > 40:
        return None
    if not re.fullmatch(r"[A-Za-z0-9/._]+", text):
        return None
    return text


def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _clean(value, max_len: int) -> str | None:
    text = " ".join(str(value or "").split())
    return text[:max_len] if text else None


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


def _pick(headers: list[str], aliases: tuple[str, ...], override: str | None):
    available = ", ".join(header for header in headers if header) or "(none)"
    if override:
        target = _key(override)
        for header in headers:
            if _key(header) == target:
                return header
        raise ImportFormatError(
            f"Column {override!r} was not found. Available columns: {available}."
        )
    for alias in aliases:
        target = _key(alias)
        for header in headers:
            if _key(header) == target:
                return header
    for alias in sorted(aliases, key=len, reverse=True):
        target = _key(alias)
        if len(target) < 4:
            continue
        for header in headers:
            if target in _key(header):
                return header
    return None


def parse_file(content: bytes, mapping: dict | None = None) -> ParsedFile:
    """Parse an uploaded roster into normalised rows."""
    if not content:
        raise ImportFormatError("The file is empty.")
    if len(content) > MAX_IMPORT_BYTES:
        raise ImportFormatError(
            f"The file is larger than {MAX_IMPORT_BYTES // (1024 * 1024)} MB."
        )
    text = _decode(content)
    if not text.strip():
        raise ImportFormatError("The file is empty.")

    delimiter = _detect_delimiter(text)
    table = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter)]
    header_index = next(
        (index for index, row in enumerate(table) if any(cell.strip() for cell in row)),
        None,
    )
    if header_index is None:
        raise ImportFormatError("The file is empty.")

    headers = [cell.strip() for cell in table[header_index]]
    if len([header for header in headers if header]) < 2:
        raise ImportFormatError(
            "Could not detect at least two columns. Use a CSV file with a header row."
        )

    overrides = mapping or {}
    id_header = _pick(headers, _ID_ALIASES, overrides.get("id"))
    phone_header = _pick(headers, _PHONE_ALIASES, overrides.get("phone"))
    if not id_header or not phone_header:
        available = ", ".join(header for header in headers if header)
        raise ImportFormatError(
            "The file needs a student ID column and a phone column. "
            f"Found columns: {available}."
        )
    if id_header == phone_header:
        raise ImportFormatError("The student ID and phone columns must be different.")

    name_header = _pick(headers, _NAME_ALIASES, overrides.get("name"))
    programme_header = _pick(headers, _PROGRAMME_ALIASES, overrides.get("programme"))
    semester_header = _pick(headers, _SEMESTER_ALIASES, overrides.get("semester"))

    positions = {header: index for index, header in enumerate(headers)}
    data_rows = [
        (offset, cells)
        for offset, cells in enumerate(table[header_index + 1:], start=header_index + 2)
        if any(str(cell).strip() for cell in cells)
    ]
    if len(data_rows) > MAX_ROWS:
        raise ImportFormatError(f"The file has more than {MAX_ROWS} rows.")
    if not data_rows:
        raise ImportFormatError("The file has a header but no student rows.")

    def cell(cells, header):
        if not header:
            return ""
        position = positions.get(header)
        if position is None or position >= len(cells):
            return ""
        return str(cells[position]).strip()

    rows = []
    for line, cells in data_rows:
        rows.append(
            ParsedRow(
                line=line,
                student_id=normalize_student_id(cell(cells, id_header)),
                phone=normalize_phone(cell(cells, phone_header)),
                full_name=_clean(cell(cells, name_header), 150),
                programme=_clean(cell(cells, programme_header), 100),
                semester=_clean(cell(cells, semester_header), 10),
            )
        )

    return ParsedFile(
        headers=headers,
        mapping={
            "id": id_header,
            "phone": phone_header,
            "name": name_header,
            "programme": programme_header,
            "semester": semester_header,
        },
        rows=rows,
    )


def _candidates(db, student_id: str, phone: str):
    rows = []
    for column, value in (
        (Student.id_number, student_id),
        (Student.registered_phone, phone),
        (Student.phone_number, phone),
    ):
        for row in db.query(Student).filter(column == value).all():
            if not any(row is seen for seen in rows):
                rows.append(row)
    return rows


def _is_placeholder_name(name) -> bool:
    text = str(name or "").strip()
    return not text or text.startswith("WhatsApp ")


def _as_uuid(value):
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            return None
    return None


def plan_import(
    db,
    parsed: ParsedFile,
    *,
    dry_run: bool = True,
    filename: str = "",
) -> dict:
    """Match imported rows to students and build a reviewable report."""
    counts = {
        "updated": 0,
        "created": 0,
        "unchanged": 0,
        "skipped": 0,
        "conflicts": 0,
    }
    results: list[dict] = []
    seen_ids: dict[str, str] = {}
    seen_phones: dict[str, str] = {}
    matched: set[int] = set()
    matched_count = 0

    def record(line, student_id, phone, action, reason=None, fields=None):
        counts[_ACTION_COUNTS[action]] += 1
        entry = {
            "line": line,
            "student_id": student_id or "",
            "phone": mask_phone(phone) if phone else "",
            "action": action,
        }
        if reason:
            entry["reason"] = reason
        if fields:
            entry["fields"] = fields
        results.append(entry)

    for row in parsed.rows:
        if not row.student_id:
            record(row.line, "", row.phone, "skip", "missing_or_invalid_student_id")
            continue
        if not row.phone:
            record(row.line, row.student_id, "", "skip", "missing_or_invalid_phone")
            continue

        if row.student_id in seen_ids:
            if seen_ids[row.student_id] == row.phone:
                record(row.line, row.student_id, row.phone, "skip", "duplicate_row")
            else:
                record(
                    row.line,
                    row.student_id,
                    row.phone,
                    "conflict",
                    "duplicate_student_id_in_file",
                )
            continue
        if row.phone in seen_phones:
            record(row.line, row.student_id, row.phone, "conflict", "duplicate_phone_in_file")
            continue
        seen_ids[row.student_id] = row.phone
        seen_phones[row.phone] = row.student_id

        candidates = _candidates(db, row.student_id, row.phone)
        if len(candidates) > 1:
            record(row.line, row.student_id, row.phone, "conflict", "multiple_students_match")
            continue

        if candidates:
            student = candidates[0]
            marker = id(student)
            if marker in matched:
                record(
                    row.line,
                    row.student_id,
                    row.phone,
                    "conflict",
                    "student_matched_by_multiple_rows",
                )
                continue
            matched.add(marker)
            matched_count += 1

            existing_id = str(getattr(student, "id_number", "") or "").strip()
            existing_registered = str(getattr(student, "registered_phone", "") or "").strip()
            if existing_id and normalize_student_id(existing_id) != row.student_id:
                record(
                    row.line,
                    row.student_id,
                    row.phone,
                    "conflict",
                    "student_id_mismatch",
                )
                continue
            if existing_registered:
                existing_norm = normalize_phone(existing_registered) or existing_registered
                if existing_norm != row.phone:
                    record(
                        row.line,
                        row.student_id,
                        row.phone,
                        "conflict",
                        "registered_phone_conflict",
                    )
                    continue

            planned = []
            if not existing_id:
                planned.append(("id_number", row.student_id))
            if not existing_registered:
                planned.append(("registered_phone", row.phone))
            if _is_placeholder_name(getattr(student, "full_name", None)) and row.full_name:
                planned.append(("full_name", row.full_name))
            if row.programme and not str(getattr(student, "programme", "") or "").strip():
                planned.append(("programme", row.programme))
            if row.semester and not str(getattr(student, "semester", "") or "").strip():
                planned.append(("semester", row.semester))

            if planned:
                if not dry_run:
                    for attr, value in planned:
                        setattr(student, attr, value)
                record(
                    row.line,
                    row.student_id,
                    row.phone,
                    "update",
                    fields=[attr for attr, _ in planned],
                )
            else:
                record(row.line, row.student_id, row.phone, "unchanged")
            continue

        if not dry_run:
            created = Student(
                full_name=row.full_name or f"WhatsApp {row.phone}",
                phone_number=row.phone,
                id_number=row.student_id,
                registered_phone=row.phone,
                onboarding_state="new",
                otp_verified=False,
            )
            if row.programme:
                created.programme = row.programme
            if row.semester:
                created.semester = row.semester
            db.add(created)
        record(row.line, row.student_id, row.phone, "create")

    return {
        "dry_run": bool(dry_run),
        "filename": filename,
        "headers": parsed.headers,
        "mapping": parsed.mapping,
        "total_rows": len(parsed.rows),
        "matched": matched_count,
        "updated": counts["updated"],
        "created": counts["created"],
        "unchanged": counts["unchanged"],
        "skipped": counts["skipped"],
        "conflicts": counts["conflicts"],
        "truncated": len(results) > MAX_REPORT_ROWS,
        "rows": results[:MAX_REPORT_ROWS],
    }


def run_import(
    db,
    content: bytes,
    *,
    dry_run: bool = True,
    filename: str = "",
    imported_by=None,
    mapping: dict | None = None,
) -> dict:
    """Parse, plan, and (unless dry run) apply the import with an audit row."""
    parsed = parse_file(content, mapping)
    report = plan_import(db, parsed, dry_run=dry_run, filename=filename)
    if dry_run:
        return report

    audit = RegisteredPhoneImport(
        id=uuid4(),
        imported_by=_as_uuid(imported_by),
        filename=(filename or "")[:255],
        dry_run=False,
        total_rows=report["total_rows"],
        matched=report["matched"],
        updated=report["updated"],
        created=report["created"],
        unchanged=report["unchanged"],
        skipped=report["skipped"],
        conflicts=report["conflicts"],
        report=report,
        created_at=datetime.now(timezone.utc),
    )
    db.add(audit)
    db.commit()
    lookup_cache.invalidate_roster()
    report["import_id"] = str(audit.id)
    return report


def recent_imports(db, limit: int = 20) -> list[dict]:
    rows = (
        db.query(RegisteredPhoneImport)
        .order_by(RegisteredPhoneImport.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "import_id": str(row.id),
            "imported_by": str(row.imported_by) if row.imported_by else None,
            "filename": row.filename,
            "total_rows": row.total_rows,
            "matched": row.matched,
            "updated": row.updated,
            "created": row.created,
            "unchanged": row.unchanged,
            "skipped": row.skipped,
            "conflicts": row.conflicts,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]
