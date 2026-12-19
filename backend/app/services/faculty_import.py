"""Staff CSV import for the faculty directory (Part B2)."""

from __future__ import annotations

import codecs
import csv
import io
import re

from app.models import Department, DepartmentProgramme

MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_ROWS = 2000

_ALIASES = {
    "code": ("code", "department code", "dept code", "department_code"),
    "name": ("name", "department", "department name", "department_name"),
    "description": ("description", "about"),
    "hod_name": ("hod", "hod name", "head of department", "hod_name"),
    "hod_contact": (
        "hod contact",
        "hod phone",
        "hod email",
        "head of department contact",
        "hod_contact",
    ),
    "year_leaders": (
        "year leader",
        "year leaders",
        "year coordinator",
        "year_leaders",
    ),
    "contact": ("contact", "phone", "email", "department contact"),
    "programmes": ("programmes", "programs", "programme", "programs offered", "courses"),
    "sort_order": ("sort order", "sort_order", "order"),
}
_TEXT_FIELDS = (
    "name",
    "description",
    "hod_name",
    "hod_contact",
    "year_leaders",
    "contact",
)


class ImportFormatError(ValueError):
    """The uploaded faculty file cannot be parsed."""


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


def parse_file(content: bytes) -> list[dict]:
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
    columns = {field: _column(headers, field) for field in (*_ALIASES,)}
    if columns["code"] is None or columns["name"] is None:
        raise ImportFormatError(
            "The file needs a department code column and a department name column."
        )
    data_rows = [
        (offset, cells)
        for offset, cells in enumerate(table[header_index + 1:], start=header_index + 2)
        if any(str(cell).strip() for cell in cells)
    ]
    if len(data_rows) > MAX_ROWS:
        raise ImportFormatError(f"The file has more than {MAX_ROWS} rows.")
    if not data_rows:
        raise ImportFormatError("The file has a header but no department rows.")

    rows: list[dict] = []
    seen: set[str] = set()
    for line, cells in data_rows:
        code = _cell(cells, columns["code"]).upper()
        name = _cell(cells, columns["name"])[:120]
        if not re.fullmatch(r"[A-Z0-9_-]{2,16}", code):
            raise ImportFormatError(
                f"Line {line}: department code must be 2-16 letters or digits."
            )
        if not name:
            raise ImportFormatError(f"Line {line}: department name is required.")
        if code in seen:
            raise ImportFormatError(f"Line {line}: duplicate department code {code}.")
        seen.add(code)
        programmes_raw = _cell(cells, columns["programmes"])
        programmes = [
            item.strip()[:200]
            for item in re.split(r"[;|\n]+", programmes_raw)
            if item.strip()
        ]
        sort_text = _cell(cells, columns["sort_order"])
        try:
            sort_order = int(sort_text) if sort_text else None
        except ValueError as exc:
            raise ImportFormatError(
                f"Line {line}: sort order must be an integer."
            ) from exc
        row = {
            "line": line,
            "code": code,
            "programmes": programmes,
            "programmes_present": columns["programmes"] is not None,
            "sort_order": sort_order,
        }
        for field in _TEXT_FIELDS:
            row[field] = _cell(cells, columns[field])
        row["name"] = name
        rows.append(row)
    return rows


def run_import(db, content: bytes, *, dry_run: bool = True) -> dict:
    parsed = parse_file(content)
    preview: list[dict] = []
    created = updated = 0
    for position, row in enumerate(parsed, start=1):
        existing = db.get(Department, row["code"])
        action = "update" if existing is not None else "create"
        if existing is None:
            created += 1
        else:
            updated += 1
        preview.append(
            {
                "line": row["line"],
                "code": row["code"],
                "name": row["name"],
                "action": action,
                "programmes": row["programmes"],
            }
        )
        if dry_run:
            continue
        if existing is None:
            existing = Department(
                code=row["code"],
                name=row["name"],
                sort_order=row["sort_order"] or position,
            )
            db.add(existing)
        existing.name = row["name"]
        for field in _TEXT_FIELDS:
            if field == "name":
                continue
            value = row[field]
            if value:
                setattr(existing, field, value)
        if row["sort_order"] is not None:
            existing.sort_order = row["sort_order"]
        if row["programmes_present"]:
            _sync_programmes(db, row["code"], row["programmes"])
    if not dry_run:
        db.commit()
    return {
        "dry_run": dry_run,
        "departments": len(parsed),
        "created": created,
        "updated": updated,
        "rows": preview,
    }


def _sync_programmes(db, code: str, names: list[str]) -> None:
    current = (
        db.query(DepartmentProgramme)
        .filter(DepartmentProgramme.department_code == code)
        .all()
    )
    by_name = {row.name: row for row in current}
    wanted = set()
    for order, name in enumerate(names, start=1):
        wanted.add(name)
        row = by_name.get(name)
        if row is None:
            db.add(
                DepartmentProgramme(
                    department_code=code, name=name, sort_order=order, enabled=True
                )
            )
        else:
            row.sort_order = order
            row.enabled = True
    for row in current:
        if row.name not in wanted:
            row.enabled = False
