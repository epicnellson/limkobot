"""Answer personal class, semester and programme questions from uploaded lists.

Looks the student's saved ID number up in the text of ``Academics`` documents
(class lists and exam attendance lists) and reports the class header nearest to
the matching row. Pure text matching: it never parses PDFs at request time.
"""

from __future__ import annotations

import re

from app.models import Document, User
from app.services import class_lists, onboarding

_CLASS_QUESTION_RE = re.compile(
    r"(?i)\b(?:"
    r"what class am i(?: in)?|which class am i(?: in)?|"
    r"what classes am i(?: in)?|which classes am i(?: in)?|"
    r"what class do i(?: belong to| study in)?|"
    r"what(?:'s| is) my class(?: name)?|"
    r"my classes|my class|"
    r"am i in (?:which|what) class|"
    r"what semester am i(?: in)?|which semester am i(?: in)?|"
    r"what(?:'s| is) my semester|my semester|"
    r"what programme am i(?: in)?|which programme am i(?: in)?|"
    r"what program am i(?: in)?|which program am i(?: in)?|"
    r"what(?:'s| is) my (?:programme|program)|"
    r"my (?:programme|program)|"
    r"what level am i|which level am i|my level|"
    r"my class time\s*[- ]?\s*table|"
    r"my exam (?:schedule|timetable)|when (?:is|are) my exams?|"
    r"mi (?:class|semester|programme|program)|"
    r"wetin (?:na )?mi (?:class|semester|programme|program)|"
    r"(?:which|what) class i dey"
    r")\b"
)
_CLASS_LINE_RE = re.compile(r"(?im)^\s*CLASS:\s*(.+)$")
_SEMESTER_VALUE = r"(?:1[0-2]|[1-9])"
_SEMESTER_RE = re.compile(
    rf"(?i)\b(?:semester|sem)[\s.:#/()\-]*(?<!\d)({_SEMESTER_VALUE})(?!\d)"
)
_HEADER_SEMESTER_RE = re.compile(
    rf"(?im)^Semester\(s\):\s*(?<!\d)({_SEMESTER_VALUE})\b"
)
_HEADER_PROGRAMME_RE = re.compile(r"(?im)^Programme\(s\):\s*(.+)$")
_CORRECTION_RE = re.compile(
    r"(?i)^\s*(?:no|nope|not|actually|sorry|wrong|correction)\b[^\n]*?"
    rf"\bsem(?:ester)?\b[\s.:#/()\-]*(?<!\d)({_SEMESTER_VALUE})(?!\d)"
)
_SELF_SEMESTER_RE = re.compile(
    r"(?i)\bi\s*(?:am|'m)\s*(?:now\s*)?in\s+sem(?:ester)?\b"
    rf"[\s.:#/()\-]*(?<!\d)({_SEMESTER_VALUE})(?!\d)"
)

_NOT_FOUND = (
    "I could not find student ID {student_id} in the class lists I have right "
    "now. Please check the number, or ask a staff member to update the list. "
    "If you tell me your programme and semester, I can still help with your "
    "timetable."
)


def is_class_question(message_text: str) -> bool:
    return _CLASS_QUESTION_RE.search(message_text or "") is not None


def _semester(class_name: str) -> str | None:
    match = _SEMESTER_RE.search(class_name or "")
    return match.group(1) if match else None


def _header_semester(content: str) -> str | None:
    match = _HEADER_SEMESTER_RE.search(content or "")
    return match.group(1) if match else None


def _header_programme(content: str) -> str | None:
    match = _HEADER_PROGRAMME_RE.search(content or "")
    if match is None:
        return None
    value = match.group(1).strip()
    return None if ";" in value else (value or None)


def semester_correction(message_text: str) -> str | None:
    """Return the semester from a short self-correction, or None."""
    for pattern in (_CORRECTION_RE, _SELF_SEMESTER_RE):
        match = pattern.search(message_text or "")
        if match:
            return match.group(1)
    return None


def apply_correction(db, student, message_text: str) -> tuple[str, str, str] | None:
    """Store a semester self-correction and confirm it, or return None."""
    value = semester_correction(message_text)
    if value is None:
        return None
    student.semester = value
    student.pending_intent = None
    return (
        f"Thanks, I have noted that you are in Semester {value}. If that is "
        "still not right, tell a staff member so the class list can be fixed.",
        "class_lookup",
        "class",
    )


def _programme_after_class(before: str, class_line: re.Match[str] | None) -> str | None:
    if class_line is None:
        return None
    tail = before[class_line.end():].splitlines()[:4]
    found = class_lists.detect_programmes("\n".join(tail))
    return found[0] if found else None


def _row_name(content: str, student_id: str) -> str | None:
    pattern = re.compile(
        rf"(?<!\d){re.escape(student_id)}(?!\d)\s+([A-Za-z][A-Za-z .'\-]*?)\s*(?:Male|Female)\b",
        re.IGNORECASE,
    )
    match = pattern.search(content)
    return " ".join(match.group(1).split()) if match else None


def _extract(content: str, student_id: str) -> dict | None:
    match = re.search(rf"(?<!\d){re.escape(student_id)}(?!\d)", content or "")
    if match is None:
        return None

    before = content[: match.start()]
    class_lines = list(_CLASS_LINE_RE.finditer(before))
    class_line = class_lines[-1] if class_lines else None

    class_name = ""
    if class_line is not None:
        value = re.split(r"\bNO\.?\s*OF\b", class_line.group(1), maxsplit=1)[0]
        class_name = " ".join(value.split()).strip(" -:|/")

    semester = _semester(class_name) or _header_semester(content)
    programme = _programme_after_class(before, class_line) or _header_programme(content)

    return {
        "class_name": class_name,
        "programme": programme,
        "semester": semester,
        "name": _row_name(content, student_id),
    }


def _documents_for(db, student_id: str) -> list[Document]:
    if db is None:
        return []
    try:
        return (
            db.query(Document)
            .filter(
                Document.category == "Academics",
                Document.content.like(f"%{student_id}%"),
            )
            .limit(8)
            .all()
        )
    except Exception:  # noqa: BLE001 - lookups are best effort
        return []


def _apply_profile(student, info: dict) -> None:
    """Fill name/programme from a matched row without overwriting real values."""
    name = (info.get("name") or "").strip()
    current_name = (getattr(student, "full_name", None) or "").strip()
    if name and (not current_name or current_name.lower().startswith("whatsapp ")):
        student.full_name = name[:150]
    programme = (info.get("programme") or "").strip()
    if programme and not (getattr(student, "programme", None) or "").strip():
        student.programme = programme[:100]
    semester = (info.get("semester") or "").strip()
    if semester and not (getattr(student, "semester", None) or "").strip():
        student.semester = semester[:10]


def _mark_verified(db, student) -> None:
    """A roster match verifies the student for the dashboard.

    The ID being present in an uploaded class list is the only proof of
    identity this system has, so it flips ``students.otp_verified`` and the
    matching ``users.is_verified`` row the dashboard reads. Best effort: a
    lookup failure must never block the reply.
    """
    if getattr(student, "otp_verified", None) is not True:
        student.otp_verified = True
    phone = (getattr(student, "phone_number", None) or "").strip()
    if not phone:
        return
    try:
        user = db.query(User).filter(User.phone == phone).one_or_none()
    except Exception:  # noqa: BLE001 - verification must not break the reply
        return
    if user is not None and not user.is_verified:
        user.is_verified = True


def resolve_identity(db, student) -> dict | None:
    """Look the saved student ID up in the class lists and fill the profile.

    Called right after an ID is captured so the bot can greet the student by
    name and answer class/semester questions without asking for the ID again.
    Returns the matched info (with ``title``) or ``None``.
    """
    student_id = (getattr(student, "id_number", None) or "").strip()
    if not student_id:
        return None
    for doc in _documents_for(db, student_id):
        info = _extract(doc.content or "", student_id)
        if info is None:
            continue
        info["title"] = doc.title
        _apply_profile(student, info)
        _mark_verified(db, student)
        return info
    return None


def _needs_identity(student) -> bool:
    name = (getattr(student, "full_name", None) or "").strip()
    programme = (getattr(student, "programme", None) or "").strip()
    placeholder = not name or name.lower().startswith("whatsapp ")
    return placeholder or not programme


def ensure_identity(db, student) -> dict | None:
    """Backfill name/programme for a saved ID that onboarding never resolved."""
    if not (getattr(student, "id_number", None) or "").strip():
        return None
    if not _needs_identity(student):
        return None
    return resolve_identity(db, student)


def answer(db, student) -> tuple[str, str, str] | None:
    """Return (reply, intent, routing) for a class question, or None if not one."""
    student_id = (getattr(student, "id_number", None) or "").strip()
    if not student_id:
        student.onboarding_state = onboarding.ID_ONLY
        student.pending_intent = "class_lookup"
        return onboarding.NEED_ID, "class_lookup", "class"

    docs = _documents_for(db, student_id)

    found: list[dict] = []
    seen: set[str] = set()
    for doc in docs:
        info = _extract(doc.content or "", student_id)
        if info is None:
            continue
        key = (info["class_name"] or doc.title).strip().lower()
        if key in seen:
            continue
        seen.add(key)
        info["title"] = doc.title
        found.append(info)
        if len(found) >= 3:
            break

    if not found:
        # Keep a timetable follow-up alive so "BSEM 1101, Semester 3" still
        # gets a useful answer even when the ID is not in the class list.
        student.pending_intent = "timetable_lookup"
        return _NOT_FOUND.format(student_id=student_id), "class_lookup", "class"

    student.pending_intent = None
    _mark_verified(db, student)
    for info in found:
        _apply_profile(student, info)
    programme = next((item["programme"] for item in found if item["programme"]), None)
    if programme and not (getattr(student, "programme", None) or "").strip():
        student.programme = programme[:100]

    if len(found) == 1:
        info = found[0]
        semester = (getattr(student, "semester", None) or "").strip() or info["semester"]
        lines = [
            (
                f"You are in {info['class_name']}."
                if info["class_name"]
                else f"I found your student ID {student_id} in {info['title']}."
            )
        ]
        if info["programme"]:
            lines.append(f"Programme: {info['programme']}")
        if semester:
            lines.append(f"Semester: {semester}")
        lines.append("")
        lines.append("If this is not you, reply with the correct student ID.")
        return "\n".join(lines), "class_lookup", "class"

    lines = [f"I found your student ID {student_id} in these class lists:"]
    for info in found:
        label = info["class_name"] or info["title"]
        detail = []
        if info["programme"]:
            detail.append(info["programme"])
        semester = (getattr(student, "semester", None) or "").strip() or info["semester"]
        if semester:
            detail.append(f"Semester {semester}")
        suffix = f" ({', '.join(detail)})" if detail else ""
        lines.append(f"- {label}{suffix}")
    lines.append("")
    lines.append("If one of these is not you, reply with the correct student ID.")
    return "\n".join(lines), "class_lookup", "class"
