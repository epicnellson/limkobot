"""Answer exam timetable/schedule questions from uploaded exam documents.

Exam timetables are uploaded as programme/semester blocks. The lookup reads the
newest matching document, picks the block for the student's programme/semester,
and returns only that block so no table row is ever cut off. Attendance lists are
never treated as schedules because they contain student names and ID numbers.
"""

from __future__ import annotations

import re

from app.models import Document
from app.services import (
    class_lists,
    class_lookup,
    programme_aliases,
    timetable_lookup,
)

_QUESTION_RE = re.compile(
    r"(?i)\b(?:"
    r"exam(?:ination)? (?:schedule|timetable|dates?|time table)|"
    r"my exam(?:ination)? (?:schedule|timetable|dates?)|"
    r"when (?:is|are) my exams?|"
    r"what (?:is|are) my exam (?:dates?|schedule|timetable)"
    r")\b"
)

_STRONG_MARKERS = (
    "title of examination",
    "examination timetable",
    "exam timetable",
    "exam schedule",
    "examination schedule",
)
_TITLE_EXAM_RE = re.compile(r"(?i)\bexam(?:ination)?\b")
_TITLE_SCHEDULE_RE = re.compile(r"(?i)\b(?:timetable|schedule|dates?)\b")
_ATTENDANCE_RE = re.compile(r"(?i)\battendance list\b")
_STUDENT_ROW_RE = re.compile(r"(?m)^\s*\d{1,4}\s+\d{6,15}\s+")
_BOUNDARY_RE = re.compile(
    r"(?im)^\s*(?:programme|program|class|faculty|department|school|"
    r"examination timetable)\b[^\n]*$"
)
_HINT_QUESTION_RE = re.compile(
    r"(?i)^(?:what|when|where|who|why|how|is|are|do|does|can|could)\b"
)
_ID_RE = re.compile(r"(?i)^(?:id|reg|student)?[\s:.\-]*(\d{6,15})$")

_NO_EXAM = (
    "I don't have an exam timetable uploaded yet. Please ask a staff member to "
    "upload the current exam timetable."
)
_NO_MATCH = (
    "I couldn't match those exams to your programme yet. Reply with your "
    "programme name or your student ID and I'll send just your exams."
)


def _norm(value: str | None) -> str:
    return programme_aliases.normalize(value)


def is_exam_question(message_text: str) -> bool:
    return _QUESTION_RE.search(message_text or "") is not None


def _looks_like_attendance(content: str) -> bool:
    return bool(_ATTENDANCE_RE.search(content) or _STUDENT_ROW_RE.search(content))


def _is_exam_document(doc) -> bool:
    title = getattr(doc, "title", "") or ""
    content = (getattr(doc, "content", "") or "").lower()
    if _TITLE_EXAM_RE.search(title):
        return True
    return any(marker in content for marker in _STRONG_MARKERS)


def _is_schedule_document(doc) -> bool:
    content = getattr(doc, "content", "") or ""
    if not _is_exam_document(doc) or _looks_like_attendance(content):
        return False
    title = getattr(doc, "title", "") or ""
    if _TITLE_EXAM_RE.search(title) and _TITLE_SCHEDULE_RE.search(title):
        return True
    return any(marker in content.lower() for marker in _STRONG_MARKERS)


def _schedule_documents(db) -> list:
    if db is None:
        return []
    try:
        rows = (
            db.query(Document)
            .filter(
                Document.title.ilike("%exam%")
                | Document.title.ilike("%examination%")
                | Document.content.ilike("%examination timetable%")
                | Document.content.ilike("%exam timetable%")
                | Document.content.ilike("%title of examination%")
                | (Document.category == "Exams")
            )
            .order_by(Document.updated_at.desc())
            .limit(20)
            .all()
        )
    except Exception:  # noqa: BLE001 - table/columns may be unavailable
        rows = []
    return [doc for doc in rows if _is_schedule_document(doc)]


def _blocks(content: str) -> list[str]:
    text = (content or "").replace("\r\n", "\n").replace("\r", "\n")
    matches = list(_BOUNDARY_RE.finditer(text))
    if matches:
        blocks: list[str] = []
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            chunk = text[match.start():end].strip()
            if chunk:
                blocks.append(chunk)
        return blocks

    raw = [part.strip() for part in re.split(r"\n\s*\n", text)]
    blocks = [part for part in raw if part and len(part.splitlines()) >= 2]
    return blocks or ([text.strip()] if text.strip() else [])


def _block_info(block: str) -> tuple[tuple[str, ...], tuple[int, ...], str]:
    head = "\n".join(block.splitlines()[:2])
    return (
        class_lists.detect_programmes(block),
        class_lists.detect_semesters(block),
        programme_aliases.class_code(head),
    )


def _label(info) -> str:
    programmes, _semesters, code = info
    if programmes:
        return programmes[0]
    return code or ""


def _labels(docs: list) -> list[str]:
    labels: list[str] = []
    seen: set[str] = set()
    for doc in docs:
        for block in _blocks(getattr(doc, "content", "") or ""):
            label = _label(_block_info(block))
            key = _norm(label)
            if key and key not in seen:
                seen.add(key)
                labels.append(label)
            if len(labels) >= 10:
                return labels
    return labels


def _best_label(text: str, labels: list[str]) -> str | None:
    key = _norm(text)
    if not key:
        return None
    for label in labels:
        if _norm(label) == key:
            return label
    for label in labels:
        value = _norm(label)
        if value.rstrip("F") == key.rstrip("F"):
            return label
        if value.startswith(key) or key.startswith(value):
            return label
    code = programme_aliases.class_code(text)
    if code:
        for label in labels:
            if programme_aliases.class_code(label) == code:
                return label
    return None


def _student_semester(db, student) -> str | None:
    student_id = (getattr(student, "id_number", None) or "").strip()
    if not student_id or db is None:
        return None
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
        if info and info.get("semester"):
            return str(info["semester"])
    return None


def _match_block(blocks: list[str], keys: list[str], semester: str | None,
                 doc_semesters: tuple[int, ...]):
    best = None
    best_score = 0
    for block in blocks:
        programmes, semesters, code = _block_info(block)
        values = [_norm(programme) for programme in programmes if programme]
        if code:
            values.append(_norm(code))

        score = 0
        for key in keys:
            for value in values:
                if not key or not value:
                    continue
                if value.rstrip("F") == key.rstrip("F"):
                    score = max(score, 3)
                elif value.startswith(key) or key.startswith(value):
                    score = max(score, 2)

        block_semesters = set(semesters) if semesters else set(doc_semesters)
        if semester and any(str(semester) == str(value) for value in block_semesters):
            score += 1

        if score > best_score:
            best_score = score
            best = (block, (programmes, semesters or doc_semesters, code))
    return best if best_score >= 2 else None


def _format_block(block: str, info) -> str:
    programmes, semesters, code = info
    label = programmes[0] if programmes else code
    first_line = (block.splitlines()[0] if block else "").lower()
    title = "*Exam timetable*"
    if label and label.lower() not in first_line:
        title = f"*Exam timetable – {label}*"
    if semesters:
        title += f" (Semester {semesters[0]})"
    return f"{title}\n\n{block}"


def _ask_for_programme(docs: list) -> str:
    labels = _labels(docs)
    if not labels:
        return _NO_MATCH
    listing = "\n".join(f"- {label}" for label in labels)
    return (
        "I have the exam timetable. Which programme and semester are you in?\n\n"
        f"Programmes covered:\n{listing}\n\n"
        "Reply with your programme name or your student ID and I'll send just "
        "your exam dates."
    )


def answer(db, student, message_text: str = "") -> tuple[str, str, str]:
    """Return (reply, intent, routing) with the matching exam block."""
    docs = _schedule_documents(db)
    if not docs:
        return _NO_EXAM, "exam_schedule", "exam"

    keys: list[str] = []
    if student is not None:
        try:
            keys = timetable_lookup._candidate_keys(db, student)
        except Exception:  # noqa: BLE001 - fall back to asking for a programme
            keys = []
    semester = _student_semester(db, student) if student is not None else None

    for doc in docs:
        content = getattr(doc, "content", "") or ""
        blocks = _blocks(content)
        if not blocks:
            continue
        doc_semesters = class_lists.detect_semesters(content)
        match = _match_block(blocks, keys, semester, doc_semesters)
        if match is not None:
            block, info = match
            return _format_block(block, info), "exam_schedule", "exam"

    if not keys:
        return _ask_for_programme(docs), "exam_schedule", "exam"
    return _NO_MATCH, "exam_schedule", "exam"


def answer_hint(db, student, message_text: str):
    """Resolve a programme/student ID reply while an exam schedule is pending."""
    text = " ".join((message_text or "").split())
    if not text or len(text) > 80:
        return None

    id_match = _ID_RE.match(text)
    if id_match is not None:
        student.id_number = id_match.group(1)
        return answer(db, student)

    if "?" in text or _HINT_QUESTION_RE.match(text):
        return None

    label = _best_label(text, _labels(_schedule_documents(db)))
    if label is None:
        return None
    student.programme = label[:100]
    return answer(db, student)
