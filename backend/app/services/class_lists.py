"""Detect programme and semester metadata in uploaded class lists.

Pure text heuristics: no I/O and no PDF parsing. Detection only enriches
documents that look like class lists or timetables, so ordinary knowledge-base
uploads keep their original content.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PROGRAMME_LABEL_RE = re.compile(
    r"^(?:(?:programme|program|course)(?:\s+of\s+study)?)\s*[:\-\u2013]\s*(.+)$",
    re.IGNORECASE,
)

_DEGREE_PREFIXES = (
    r"B\.?\s?Sc\.?",
    r"B\.?\s?A\.?",
    r"B\.?\s?Eng\.?",
    r"B\.?\s?Ed\.?",
    r"B\.?\s?Com\.?",
    r"LL\.?\s?B\.?",
    r"Bachelor(?:'s)?",
    r"Dip(?:loma)?",
    r"HND",
    r"M\.?\s?Sc\.?",
    r"M\.?\s?A\.?",
    r"M\.?\s?Eng\.?",
    r"MBA",
    r"LL\.?\s?M\.?",
    r"Master(?:'s)?",
    r"Postgraduate\s+Diploma",
    r"Advanced\s+Diploma",
    r"PGDip",
    r"Certificate",
    r"Foundation",
)
_DEGREE_RE = re.compile(
    r"^(?:" + "|".join(_DEGREE_PREFIXES) + r")(?=\s|$|[.,:;])",
    re.IGNORECASE,
)

_BANNED_TOKENS = {
    "semester",
    "sem",
    "student",
    "students",
    "matric",
    "matriculation",
    "index",
    "code",
    "level",
    "page",
    "total",
    "name",
    "names",
    "number",
    "date",
    "signature",
    "gender",
    "remark",
    "remarks",
    "status",
}

_CLASS_LIST_HINTS = (
    "class list",
    "classlist",
    "class-list",
    "student list",
    "students list",
    "attendance list",
    "updated list",
    "update list",
    "exam list",
    "examination list",
    "exam schedule",
    "examination schedule",
    "exam timetable",
    "examination timetable",
    "title of examination",
    "nominal roll",
    "matric",
    "index number",
    "index no",
    "timetable",
    "time table",
    "semester list",
)

_SEMESTER_GROUP_RE = re.compile(r"(?i)\bsemesters?\b([^\n.;]{0,30})")
_SEMESTER_VALUE = r"(?:1[0-2]|[1-9])"
_SINGLE_DIGIT_RE = re.compile(rf"(?<!\d)({_SEMESTER_VALUE})(?!\d)")
_SEMESTER_ORDINAL_RE = re.compile(
    rf"(?i)\b({_SEMESTER_VALUE})(?:st|nd|rd|th)\s+semester\b"
)
_SEMESTER_WORDS = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
}
_SEMESTER_WORD_RE = re.compile(
    r"(?i)\b(" + "|".join(_SEMESTER_WORDS) + r")\s+semester\b"
)


def _clean(value: str) -> str:
    text = " ".join((value or "").split())
    return text.strip(" \t-–—:|•*")


def _strip_suffixes(name: str) -> str:
    text = re.sub(
        r"(?i)\s*[-\u2013|,;:]?\s*\b(?:semester|sem)\b.*$", "", name
    )
    text = re.sub(
        r"(?i)\s*[-\u2013|,;:]?\s*\b(?:class\s*list|classlist|timetable|"
        r"time\s+table)\b.*$",
        "",
        text,
    )
    text = re.sub(r"\b(?:19|20)\d{2}\s*/\s*(?:19|20)\d{2}\b", "", text)
    text = re.sub(r"\b(?:19|20)\d{2}\b", "", text)
    return _clean(text)


def _valid_programme(name: str) -> bool:
    text = _clean(name)
    words = text.split()
    if not text or len(text) < 3 or len(text) > 90:
        return False
    if not 1 <= len(words) <= 12:
        return False
    if len(words) == 1 and text.upper() not in {"MBA", "MSC", "BSC", "HND"}:
        return False
    if sum(character.isdigit() for character in text) > 2:
        return False
    tokens = {re.sub(r"[^a-z]", "", word.lower()) for word in words}
    if tokens & _BANNED_TOKENS:
        return False
    letters = sum(character.isalpha() for character in text)
    return letters >= 3 and letters / max(1, len(text)) >= 0.5


def _programme_from_line(line: str) -> str | None:
    cleaned = _clean(line)
    if not cleaned:
        return None
    match = _PROGRAMME_LABEL_RE.match(cleaned)
    if match:
        candidate = _clean(match.group(1))
    else:
        candidate = cleaned
        if not _DEGREE_RE.match(candidate):
            return None
    candidate = _strip_suffixes(candidate)
    return candidate if _valid_programme(candidate) else None


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def detect_programmes(text: str | None) -> tuple[str, ...]:
    """Return deduplicated programme names in first-seen order."""
    found: list[str] = []
    seen: set[str] = set()
    for cell in re.split(r"[\r\n]+|\s{2,}", text or ""):
        name = _programme_from_line(cell)
        if not name:
            continue
        key = _key(name)
        if key in seen:
            continue
        seen.add(key)
        found.append(name)
        if len(found) >= 30:
            break
    return tuple(found)


def detect_semesters(text: str | None) -> tuple[int, ...]:
    """Return semester numbers in ascending order."""
    body = text or ""
    numbers: set[int] = set()
    for tail in _SEMESTER_GROUP_RE.findall(body):
        numbers.update(int(value) for value in _SINGLE_DIGIT_RE.findall(tail))
    numbers.update(int(value) for value in _SEMESTER_ORDINAL_RE.findall(body))
    for word in _SEMESTER_WORD_RE.findall(body):
        numbers.add(_SEMESTER_WORDS[word.lower()])
    return tuple(sorted(numbers))


@dataclass(frozen=True)
class DetectedMetadata:
    semesters: tuple[int, ...]
    programmes: tuple[str, ...]

    def has_any(self) -> bool:
        return bool(self.semesters or self.programmes)

    def as_dict(self) -> dict:
        return {
            "semesters": list(self.semesters),
            "programmes": list(self.programmes),
        }


def detect(text: str | None) -> DetectedMetadata:
    return DetectedMetadata(
        semesters=detect_semesters(text),
        programmes=detect_programmes(text),
    )


def looks_like_class_list(text: str | None, hint: str = "") -> bool:
    sample = f"{hint}\n{(text or '')[:4000]}".lower()
    return any(marker in sample for marker in _CLASS_LIST_HINTS)


def looks_like_student_record_name(*parts: str | None) -> bool:
    """Return True when a title or filename hints at a class list."""
    sample = " ".join(part or "" for part in parts).lower()
    return any(marker in sample for marker in _CLASS_LIST_HINTS)


def is_student_record(text: str | None, *, title: str = "") -> bool:
    """Return True for uploads that contain named student records.

    Exam timetables and lecture timetables are not student records. The
    attendance sheets and class lists are, and they must never be indexed for
    retrieval because chunks can be sent to the answer model.
    """
    sample = f"{title}\n{(text or '')[:12000]}".lower()
    title_lower = (title or "").lower()
    if any(
        marker in title_lower
        for marker in (
            "class list",
            "class_list",
            "class-list",
            "nominal roll",
            "attendance list",
        )
    ):
        return True
    if "nominal roll" in sample:
        return True
    if "attendance list" in sample and (
        "id number" in sample or "full name" in sample
    ):
        return True
    if "class list" in sample or "class_list" in sample or "class-list" in sample:
        return "id number" in sample or "full name" in sample or "student id" in sample
    return False


def _with_header(text: str, metadata: DetectedMetadata) -> str:
    lines = ["[Auto-detected metadata]"]
    if metadata.semesters:
        lines.append(
            "Semester(s): " + ", ".join(str(value) for value in metadata.semesters)
        )
    if metadata.programmes:
        lines.append("Programme(s): " + "; ".join(metadata.programmes))
    lines.append("[/Auto-detected metadata]")
    header = "\n".join(lines)
    return f"{header}\n\n{text.lstrip()}"


def enrich(
    text: str, *, hint: str = ""
) -> tuple[str, DetectedMetadata, bool]:
    """Return (content, detection, applied).

    Content is prefixed with a small metadata header only for class lists and
    timetables, so the retrieved text can answer programme/semester questions.
    """
    metadata = detect(text)
    applied = metadata.has_any() and (
        looks_like_class_list(text, hint) or len(metadata.programmes) >= 2
    )
    if not applied:
        return text, metadata, False
    return _with_header(text, metadata), metadata, True
