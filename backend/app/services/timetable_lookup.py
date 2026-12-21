"""Answer "what is my timetable?" from the department timetable data.

Timetable slots are imported from the department JPEGs into ``timetable_slots``
(see ``backend/scripts/import_timetables.py``). When the table has not been
populated yet the same data is read from the bundled JSON snapshot, so the
feature works before the importer runs. Structured OCR fields are used when
present and the raw cell text is the fallback, so a slot never renders blank.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import date, timedelta
from pathlib import Path

from app.models import Document, TimetableSlot
from app.services import class_lookup, programme_aliases

_DAY_ORDER = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
]
_TIME_ORDER = {
    "8:30-11:30": 0,
    "11:30-14:30": 1,
    "14:30-17:30": 2,
    "17:30-20:30": 3,
}

_DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "timetables.json"

_QUESTION_RE = re.compile(
    r"(?i)\b(?:"
    r"my (?:class |lecture )?time\s*[- ]?\s*table|"
    r"(?:class|lecture) time\s*[- ]?\s*table|"
    r"time\s*[- ]?\s*table|"
    r"(?:class|lecture) timetable|"
    r"my class schedule|(?:class|lecture) schedule|weekly schedule|"
    r"my lectures|my classes|"
    r"what (?:classes|lectures) do i have|"
    r"what time (?:is|are) my (?:class|classes|lectures)|"
    r"when (?:is|are|do) my (?:class|classes|lectures)|"
    r"do i have (?:class|classes|lectures)"
    r")\b"
)

_SEMESTER_RE = re.compile(r"(?i)\bsem(?:ester)?\s*[:#-]?\s*(\d{1,2})\b")

ASK_PROGRAMME = (
    "I can check the timetable for you. Tell me your programme code and "
    "semester (for example, \"BSEM 1101, Semester 3\"), or share your student ID."
)

_CLASS_CODE_RE = re.compile(r"\b([A-Z]{2,5})\s*[- ]?\s*(\d{3,4}[A-Z]?)\b", re.I)

_NO_TIMETABLE = (
    "I do not have a timetable for {programme} yet. Please ask a staff member "
    "to upload the current department timetable."
)

_LAST_SLOTS = threading.local()


def clear_last_slots() -> None:
    """Forget the timetable slots returned by the previous lookup."""
    _LAST_SLOTS.items = []


def last_slots() -> list[dict]:
    """Return the normalised slots used by the last timetable reply."""
    return list(getattr(_LAST_SLOTS, "items", []) or [])


def _remember_slots(slots: list) -> None:
    rows: list[dict] = []
    groups: dict[tuple[str, str], list] = {}
    for slot in slots:
        key = (
            _clean(_field(slot, "programme")),
            _clean(_field(slot, "semester")),
        )
        groups.setdefault(key, []).append(slot)
    for (programme, semester), group in groups.items():
        by_day: dict[str, list] = {}
        for slot in group:
            by_day.setdefault(_clean(_field(slot, "day")), []).append(slot)
        for day in _DAY_ORDER:
            ordered = sorted(
                by_day.get(day, []), key=lambda item: _time_order(_field(item, "time"))
            )
            for slot in ordered:
                course, room, lecturer = _normalise_slot(slot)
                rows.append(
                    {
                        "programme": programme,
                        "semester": semester,
                        "day": day,
                        "time": _clean(_field(slot, "time")),
                        "course": course,
                        "room": room,
                        "lecturer": lecturer,
                    }
                )
    _LAST_SLOTS.items = rows


def is_timetable_question(message_text: str) -> bool:
    return _QUESTION_RE.search(message_text or "") is not None


def _norm(value: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def _clean(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", value.replace("\ufffd", " ")).strip()


def _field(item, key: str):
    if isinstance(item, dict):
        return item.get(key)
    return getattr(item, key, None)


def _time_order(value: str | None) -> int:
    return _TIME_ORDER.get(_clean(value).replace(" ", ""), 9)


def _load_json() -> list[dict]:
    try:
        data = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows: list[dict] = []
    for timetable in data:
        for slot in timetable.get("slots", []):
            row = dict(slot)
            row["programme"] = timetable.get("programme")
            row["semester"] = timetable.get("semester")
            row["source_file"] = timetable.get("file")
            rows.append(row)
    return rows


def _load_rows(db) -> list:
    rows: list = []
    if db is not None:
        try:
            rows = (
                db.query(TimetableSlot)
                .filter(TimetableSlot.is_active.is_(True))
                .all()
            )
        except Exception:  # noqa: BLE001 - table may not exist yet on old DBs
            rows = []
    return rows if rows else _load_json()


def _as_date(value):
    if isinstance(value, date):
        return date(value.year, value.month, value.day)
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _latest_versions(rows: list) -> list:
    """Keep the newest effective version per (programme, semester)."""
    newest: dict[tuple[str, str], date] = {}
    for row in rows:
        if _field(row, "is_active") is False:
            continue
        effective = _as_date(_field(row, "effective_from"))
        if effective is None:
            continue
        key = (_norm(_field(row, "programme")), _clean(_field(row, "semester")))
        if key not in newest or effective > newest[key]:
            newest[key] = effective

    kept: list = []
    for row in rows:
        if _field(row, "is_active") is False:
            continue
        effective = _as_date(_field(row, "effective_from"))
        key = (_norm(_field(row, "programme")), _clean(_field(row, "semester")))
        if key in newest:
            if effective == newest[key]:
                kept.append(row)
        else:
            kept.append(row)
    return kept


def _class_code(class_name: str | None) -> str:
    match = _CLASS_CODE_RE.search(class_name or "")
    if match is None:
        return ""
    return _norm(match.group(1) + match.group(2))


def _candidate_keys(db, student, include_alias_codes: bool = True) -> list[str]:
    keys: list[str] = []
    programme_key = _norm(getattr(student, "programme", None))
    if programme_key:
        keys.append(programme_key)
    names = [getattr(student, "programme", None)]

    student_id = (
        (getattr(student, "id_number", None) or "").strip()
        if getattr(student, "otp_verified", False) is True
        else ""
    )
    if student_id and db is not None:
        try:
            docs = (
                db.query(Document)
                .filter(
                    Document.category == "Academics",
                    Document.content.like(f"%{student_id}%"),
                )
                .limit(8)
                .all()
            )
        except Exception:  # noqa: BLE001 - lookup is best effort
            docs = []

        for doc in docs:
            info = class_lookup._extract(doc.content or "", student_id)
            if not info:
                continue
            if not getattr(student, "programme", None) and info.get("programme"):
                student.programme = info["programme"][:100]
            if info.get("programme"):
                names.append(info["programme"])
                programme_key = _norm(info["programme"])
                if programme_key and programme_key not in keys:
                    keys.append(programme_key)
            code = _class_code(info.get("class_name"))
            if code and code not in keys:
                keys.append(code)

    if db is not None and include_alias_codes:
        for code in programme_aliases.codes_for(db, names):
            if code and code not in keys:
                keys.append(code)
    return keys


def _match(rows: list, key: str) -> list:
    exact = [row for row in rows if _norm(_field(row, "programme")) == key]
    if exact:
        return exact
    trimmed = key.rstrip("F")
    folded = [
        row
        for row in rows
        if _norm(_field(row, "programme")).rstrip("F") == trimmed
    ]
    if folded:
        return folded
    return [
        row
        for row in rows
        if _norm(_field(row, "programme")).startswith(key)
        or key.startswith(_norm(_field(row, "programme")))
    ]


def _target_days(message_text: str) -> set[str]:
    text = (message_text or "").lower()
    if "today" in text:
        return {date.today().strftime("%A")}
    if "tomorrow" in text:
        return {(date.today() + timedelta(days=1)).strftime("%A")}
    return {day for day in _DAY_ORDER if day.lower() in text}


_TITLE_RE = re.compile(r"(?i)^(?:miss|mre|mrs|mr|ms|dr|mn|me|mi|ir)\b[\.,\-]?\s*")
_TITLE_PREFIX = {
    "miss": "Miss",
    "mre": "Mr.",
    "mrs": "Mrs.",
    "mr": "Mr.",
    "ms": "Ms.",
    "dr": "Dr.",
    "mn": "Mr.",
    "me": "Mr.",
    "mi": "Mr.",
    "ir": "Mr.",
}
_NOISE_RE = re.compile(r"(?i)(?<!\S)(?=[^\s]*[?$])[^\s]+")
_MID_TITLE_RE = re.compile(r"(?i)\s+(?:mre|mrs|mr|ms|dr|mn|me|mi|ir)\b[\.,\-]?\s*")
_LECTURER_FIXES = {
    "Ajusine": "Alusine",
    "AJusine": "Alusine",
    "Ademcaa": "Ademola",
}


def _strip_ocr(text: str) -> str:
    """Drop OCR course-code garbage and trailing lecturer names from a field."""
    text = _clean(text)
    noise = _NOISE_RE.search(text)
    if noise:
        text = text[: noise.start()]
    title = _MID_TITLE_RE.search(text)
    if title:
        text = text[: title.start()]
    return text.strip(" -–—,;:|")


def _normalise_slot(slot) -> tuple[str, str, str]:
    """Return a presentable (course, room, lecturer) triple for one slot.

    The bundled snapshot was OCR'd from timetable images, so fields are often
    shifted: a lecturer can appear as the course name, and course codes contain
    ``?``/``$`` noise. This keeps the human-readable part and moves misplaced
    names to the lecturer field.
    """
    name = _clean(_field(slot, "course_name"))
    room = _clean(_field(slot, "room"))
    lecturer = _clean(_field(slot, "lecturer"))
    code = _clean(_field(slot, "course_code"))

    if _TITLE_RE.match(name) and room and not _TITLE_RE.match(room):
        if not lecturer:
            lecturer = name
        name, room = room, ""

    name = _strip_ocr(name)
    room = _strip_ocr(room)
    lecturer = _strip_ocr(lecturer)
    if lecturer:
        title = _TITLE_RE.match(lecturer)
        if title:
            word = re.match(r"[A-Za-z]+", lecturer)
            prefix = _TITLE_PREFIX.get(word.group(0).lower() if word else "", "Mr.")
            lecturer = f"{prefix} {lecturer[title.end():].strip()}"
        for wrong, right in _LECTURER_FIXES.items():
            lecturer = re.sub(rf"\b{re.escape(wrong)}\b", right, lecturer)
        lecturer = re.sub(r"\s+", " ", lecturer)
        lecturer = re.sub(r"\s+\d{1,2}$", "", lecturer).strip(" -–—,;:")
        if lecturer.lower() in {"mr", "mr.", "mrs", "mrs.", "ms", "ms.", "dr", "dr."}:
            lecturer = ""
    if not name:
        name = _strip_ocr(code)
    if not name:
        name = _strip_ocr(_field(slot, "raw")) or "Class"
    return name, room, lecturer


def _slot_line(slot) -> str:
    time = _clean(_field(slot, "time"))
    name, room, lecturer = _normalise_slot(slot)
    head = f"{time} - {name}" if time else name

    extras = []
    if room and room.lower() not in name.lower():
        extras.append(room)
    if lecturer and lecturer.lower() not in name.lower():
        extras.append(lecturer)
    if extras:
        head += f" ({', '.join(extras)})"
    return head


def _format(slots: list) -> str:
    groups: dict[tuple[str, str], list] = {}
    for slot in slots:
        programme = _clean(_field(slot, "programme"))
        semester = _clean(_field(slot, "semester"))
        groups.setdefault((programme, semester), []).append(slot)

    blocks = []
    for (programme, semester), group in groups.items():
        title = f"*{programme}* timetable"
        if semester:
            title += f" (Semester {semester})"
        lines = [title]
        by_day: dict[str, list] = {}
        for slot in group:
            by_day.setdefault(_clean(_field(slot, "day")), []).append(slot)
        for day in _DAY_ORDER:
            if day not in by_day:
                continue
            lines.append(f"\n*{day}*")
            for slot in sorted(
                by_day[day], key=lambda item: _time_order(_field(item, "time"))
            ):
                lines.append(f"- {_slot_line(slot)}")
        if len(lines) == 1:
            lines.append("No classes listed for this programme yet.")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def answer(db, student, message_text: str = "") -> tuple[str, str, str] | None:
    """Return (reply, intent, routing) for a timetable question, or None."""
    keys = _candidate_keys(db, student)
    if not keys:
        clear_last_slots()
        return None

    rows = _latest_versions(_load_rows(db))
    matched: list = []
    for key in keys:
        matched = _match(rows, key)
        if matched:
            break
    if not matched:
        clear_last_slots()
        label = _clean(getattr(student, "programme", None)) or keys[0]
        return _NO_TIMETABLE.format(programme=label), "timetable", "timetable"

    days = _target_days(message_text)
    if days:
        narrowed = [slot for slot in matched if _field(slot, "day") in days]
        if not narrowed:
            clear_last_slots()
            label = _clean(getattr(student, "programme", None)) or key
            return (
                f"You have no classes on {', '.join(sorted(days))} for {label}.",
                "timetable",
                "timetable",
            )
        matched = narrowed

    _remember_slots(matched)
    return _format(matched), "timetable", "timetable"


def answer_from_text(db, student, message_text: str) -> tuple[str, str, str] | None:
    """Answer using a programme code (and optional semester) typed in chat.

    Used after the bot asked for a programme because the student's ID was not
    in a class list: "BSEM 1101, Semester 3" still gets a real timetable.
    """
    rows = _latest_versions(_load_rows(db))
    if not rows:
        clear_last_slots()
        return None

    text_key = _norm(message_text)
    programmes = sorted(
        {
            _norm(_field(row, "programme"))
            for row in rows
            if _field(row, "programme")
        },
        key=len,
        reverse=True,
    )
    matched_key = next(
        (key for key in programmes if key and key in text_key), ""
    )
    if not matched_key:
        student_key = _norm(getattr(student, "programme", None))
        if student_key in programmes:
            matched_key = student_key
    if not matched_key:
        clear_last_slots()
        return None

    selected = [
        row for row in rows if _norm(_field(row, "programme")) == matched_key
    ]
    semester_match = _SEMESTER_RE.search(message_text or "")
    if semester_match:
        semester = semester_match.group(1)
        by_semester = [
            row
            for row in selected
            if _clean(_field(row, "semester")) == semester
        ]
        if by_semester:
            selected = by_semester
    if not selected:
        clear_last_slots()
        return None
    _remember_slots(selected)
    return _format(selected), "timetable", "timetable"
