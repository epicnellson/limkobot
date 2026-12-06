"""Bridge human programme names and timetable programme codes.

Class lists spell programmes out ("Bachelor of Science (Hons) in Information &
Communication Technology") while department timetables use short codes
("BICT1101F"). This module harvests those pairs from the uploaded ``Academics``
documents and resolves codes for a saved programme name.
"""

from __future__ import annotations

import re

from app.models import Document, ProgrammeAlias
from app.services import class_lookup

_CLASS_LINE_RE = re.compile(r"(?im)^\s*CLASS:\s*(.+)$")
_CODE_RE = re.compile(r"\b([A-Z]{2,5})\s*[- ]?\s*(\d{3,4}[A-Z]?)\b", re.I)
_NO_OF_RE = re.compile(r"\bNO\.?\s*OF\b", re.I)


def normalize(value: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def class_code(class_name: str | None) -> str:
    """Pull a timetable-style code out of a class header, e.g. BICT1101F."""
    match = _CODE_RE.search(class_name or "")
    if match is None:
        return ""
    return normalize(match.group(1) + match.group(2))


def pairs_from_document(content: str | None) -> list[tuple[str, str]]:
    """Return (programme_name, programme_code) pairs found in one document."""
    text = content or ""
    header = class_lookup._header_programme(text)
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for match in _CLASS_LINE_RE.finditer(text):
        value = _NO_OF_RE.split(match.group(1), maxsplit=1)[0]
        class_name = " ".join(value.split()).strip(" -:|")
        code = class_code(class_name)
        if not code:
            continue
        programme = class_lookup._programme_after_class(text, match) or header
        if not programme:
            continue
        key = (normalize(programme), code)
        if key in seen:
            continue
        seen.add(key)
        pairs.append((programme.strip(), code))
    return pairs


def _store_pairs(db, pairs) -> int:
    created = 0
    seen: set[tuple[str, str]] = set()
    for alias, code in pairs:
        key = normalize(alias)
        if not key or (key, code) in seen:
            continue
        seen.add((key, code))
        try:
            exists = (
                db.query(ProgrammeAlias)
                .filter_by(alias_key=key, programme_code=code)
                .first()
            )
        except Exception:  # noqa: BLE001 - table may not exist yet
            return created
        if exists is not None:
            continue
        db.add(
            ProgrammeAlias(
                programme_code=code[:80],
                alias=alias[:200],
                alias_key=key[:200],
            )
        )
        created += 1
    return created


def ensure_document_aliases(db, document) -> int:
    """Harvest aliases from a single document; idempotent. Returns new rows."""
    if db is None or document is None:
        return 0
    return _store_pairs(
        db, pairs_from_document(getattr(document, "content", "") or "")
    )


def ensure_aliases(db) -> int:
    """Harvest aliases from every Academics document; idempotent."""
    if db is None:
        return 0
    try:
        docs = db.query(Document).filter(Document.category == "Academics").all()
    except Exception:  # noqa: BLE001 - alias harvesting is best effort
        return 0
    return _store_pairs(
        db,
        (
            pair
            for doc in docs
            for pair in pairs_from_document(doc.content or "")
        ),
    )


def codes_for(db, names) -> list[str]:
    """Resolve timetable codes for human programme names (best effort)."""
    if db is None:
        return []
    keys: list[str] = []
    for name in names:
        key = normalize(name)
        if key and key not in keys:
            keys.append(key)
    if not keys:
        return []

    try:
        rows = (
            db.query(ProgrammeAlias)
            .filter(ProgrammeAlias.alias_key.in_(keys))
            .all()
        )
    except Exception:  # noqa: BLE001 - fall back to other strategies
        return []

    codes: list[str] = []
    for row in rows:
        code = normalize(getattr(row, "programme_code", None))
        if code and code not in codes:
            codes.append(code)
    return codes
