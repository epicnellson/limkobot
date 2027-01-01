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
    lookup_cache,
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
    "final examination",
    "module & module code",
)
_FINAL_EXAM_RE = re.compile(r"(?i)\bfinal examinations?\b")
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

# Department timetables (the "FINAL EXAMINATIONS" PDFs) are exported column by
# column, so each exam day starts with a "DAY ONE/TWO/..." marker and lists the
# class codes (e.g. "BICT 3101") that sit in that session.
_DAY_MARK_RE = re.compile(
    r"(?im)^[ \t]*DAY[ \t]+(?:ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|"
    r"TEN|ELEVEN|TWELVE|\d{1,2})\b"
)
_WEEKDAY_RE = re.compile(
    r"(?i)\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b"
)
_DATE_RE = re.compile(
    r"(?i)\b\d{1,2}(?:st|nd|rd|th)?\s+"
    r"(?:January|February|March|April|May|June|July|August|September|October|"
    r"November|December)\s*,?\s*\d{4}\b"
)
_TIME_RE = re.compile(
    r"(?i)\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\s*[-\u2013\u2014]\s*"
    r"\d{1,2}(?::\d{2})?\s*(?:am|pm)\b"
)
_CLASS_CODE_RE = re.compile(r"\b([A-Z]{2,6})\s*[- ]?\s*(\d{3,4}[A-Z]?)\b", re.I)
_MODULE_CODE_RE = re.compile(
    r"\(\s*([A-Z]{2,7})\s*[- ]?\s*(\d{3,4}[A-Z]?)\s*\)", re.I
)
_CLASS_CODE_ONLY_RE = re.compile(
    r"^\s*([A-Z]{2,6})\s*[- ]?\s*(\d{3,4}[A-Z]?)\s*$", re.I
)
# Exported exam tables list class codes at the start of a row; module codes
# appear in parentheses inside a module title and must never count as a class.
_LINE_CLASS_CODE_RE = re.compile(
    r"(?mi)^[ \t]*([A-Z]{2,6})\s*[- ]?\s*(\d{3,4}[A-Z]?)\b"
)

_NO_EXAM = (
    "I don't have an exam timetable uploaded yet. Please ask a staff member to "
    "upload the current exam timetable."
)
_NO_MATCH = (
    "I couldn't match those exams to your programme yet. Reply with your "
    "programme name or your student ID and I'll send just your exams."
)
_ASK_CLASS_CODE = (
    "I have the exam timetable. Reply with your student ID or your class code "
    "(for example \"BICT 3101\") and I'll send your exam dates."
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
    if _TITLE_EXAM_RE.search(title) or _FINAL_EXAM_RE.search(content):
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
    use_cache = lookup_cache.is_real_session(db)
    if use_cache:
        cached = lookup_cache.get_exam_documents()
        if cached is not None:
            return [lookup_cache.document_from_snapshot(item) for item in cached]
    failed = False
    try:
        rows = (
            db.query(Document)
            .filter(
                Document.title.ilike("%exam%")
                | Document.title.ilike("%examination%")
                | Document.title.ilike("%timetable%")
                | Document.content.ilike("%examination timetable%")
                | Document.content.ilike("%exam timetable%")
                | Document.content.ilike("%title of examination%")
                | Document.content.ilike("%final examination%")
                | Document.content.ilike("%module & module code%")
                | (Document.category == "Exams")
            )
            .order_by(Document.updated_at.desc())
            .limit(20)
            .all()
        )
    except Exception:  # noqa: BLE001 - table/columns may be unavailable
        rows = []
        failed = True
    documents = [doc for doc in rows if _is_schedule_document(doc)]
    if use_cache and not failed:
        lookup_cache.set_exam_documents(
            [lookup_cache.document_snapshot(doc) for doc in documents]
        )
    return documents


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


def _final_exam_sections(content: str) -> list[dict]:
    """Split a "FINAL EXAMINATIONS" timetable into its DAY ONE/TWO/... blocks.

    Some PDF page breaks drop the literal ``DAY TWO`` line, so a weekday header
    (weekday + date + time) is accepted as a session start too.
    """
    text = (content or "").replace("\r\n", "\n").replace("\r", "\n")
    day_starts = [
        (match.start(), re.sub(r"\s+", " ", match.group(0)).strip())
        for match in _DAY_MARK_RE.finditer(text)
    ]
    weekday_starts = _weekday_header_starts(text)
    if not day_starts and not weekday_starts:
        return []

    starts = sorted(day_starts + weekday_starts, key=lambda item: item[0])
    deduped: list[tuple[int, str]] = []
    for pos, label in starts:
        if deduped and pos - deduped[-1][0] < 180:
            if label and not deduped[-1][1]:
                deduped[-1] = (deduped[-1][0], label)
            elif label.startswith("DAY") and not deduped[-1][1].startswith("DAY"):
                deduped[-1] = (deduped[-1][0], label)
            continue
        deduped.append((pos, label))

    sections: list[dict] = []
    for index, (start, label) in enumerate(deduped):
        end = deduped[index + 1][0] if index + 1 < len(deduped) else len(text)
        chunk = text[start:end].strip()
        if not chunk:
            continue
        head = chunk[:500]
        weekday = _WEEKDAY_RE.search(head)
        date_match = _DATE_RE.search(head)
        time_match = _TIME_RE.search(head)
        sections.append(
            {
                "label": label,
                "weekday": weekday.group(0) if weekday else "",
                "date": date_match.group(0) if date_match else "",
                "time": time_match.group(0) if time_match else "",
                "text": chunk,
            }
        )
    return sections


def _weekday_header_starts(text: str) -> list[tuple[int, str]]:
    starts: list[tuple[int, str]] = []
    for match in _WEEKDAY_RE.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        if text[line_start:match.start()].strip():
            continue
        window = text[match.start():match.start() + 240]
        if _DATE_RE.search(window) and _TIME_RE.search(window):
            starts.append((line_start, ""))
    return starts


def _section_matches(text: str, keys: list[str]) -> bool:
    """True when a session lists a class code matching one of the student keys.

    Only row-start class codes count; a module code such as ``(DCOMP 343)`` is
    never a class. A bare prefix key (e.g. ``BICT``) matches any class code
    with that prefix, while a full class code matches exactly so semesters are
    not mixed.
    """
    values = {
        _norm(match.group(1) + match.group(2))
        for match in _LINE_CLASS_CODE_RE.finditer(text)
    }
    if not values:
        return False
    for key in keys:
        normalized = _norm(key)
        if not normalized:
            continue
        trimmed = normalized.rstrip("F")
        if any(
            value == normalized or value.rstrip("F") == trimmed
            for value in values
        ):
            return True
        if normalized.isalpha() and len(normalized) >= 3:
            if any(value.startswith(normalized) for value in values):
                return True
    return False


def _class_prefixes(keys: list[str]) -> set[str]:
    prefixes: set[str] = set()
    for key in keys:
        match = _CLASS_CODE_ONLY_RE.match(_norm(key))
        if match is not None:
            prefixes.add(match.group(1).upper())
    return prefixes


def _module_codes(text: str) -> list[str]:
    codes: list[str] = []
    for match in _MODULE_CODE_RE.finditer(text):
        code = f"{match.group(1).upper()} {match.group(2).upper()}"
        if code not in codes:
            codes.append(code)
    return codes


def _module_line_code(line: str) -> str | None:
    codes = _module_codes(line)
    return codes[0] if codes else None


def _module_prefix_pairs(text: str) -> list[tuple[str, set[str]]]:
    """Pair each module code in a session with the class prefixes under it."""
    line_prefixes = {
        match.group(1).upper() for match in _LINE_CLASS_CODE_RE.finditer(text)
    }
    pairs: list[tuple[str, set[str]]] = []
    pending: str | None = None
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        code = _module_line_code(line)
        tokens = {word.upper() for word in re.findall(r"[A-Za-z]{3,8}", line)}
        if code:
            tokens.discard(code.split()[0])
        known = tokens & line_prefixes
        if code:
            if known:
                pairs.append((code, known))
                pending = None
            else:
                pending = code
            continue
        if known and pending:
            pairs.append((pending, known))
            pending = None
    return pairs


def _modules_for_section(text: str, prefixes: set[str]) -> list[str]:
    """Return only the modules scheduled for the student's class prefixes."""
    pairs = _module_prefix_pairs(text)
    if not pairs:
        return _module_codes(text)
    if not prefixes:
        return [code for code, _names in pairs]
    codes: list[str] = []
    for code, names in pairs:
        if names & prefixes and code not in codes:
            codes.append(code)
    return codes


def _final_label(student, sections: list[dict]) -> str:
    programme = (getattr(student, "programme", None) or "").strip()
    if programme:
        return programme[:100]
    for section in sections:
        match = _LINE_CLASS_CODE_RE.search(section["text"])
        if match is not None:
            return f"{match.group(1)} {match.group(2)}"
    return ""


def _format_final_exam(
    sections: list[dict], label: str, prefixes: set[str] | None = None
) -> str:
    title = f"*Exam timetable \u2013 {label}*" if label else "*Exam timetable*"
    lines = [title, "", "Your class is scheduled in these exam sessions:"]
    for section in sections:
        lines.append("")
        when = ", ".join(
            part
            for part in (section["weekday"], section["date"], section["time"])
            if part
        )
        heading = section["label"] or ""
        if when:
            heading = f"{heading} \u2013 {when}" if heading else when
        lines.append(f"*{heading}*")
        codes = _modules_for_section(section["text"], prefixes or set())
        if codes:
            lines.append("Modules: " + ", ".join(codes))
    lines.append("")
    lines.append("Check your examination slip for your exact module and venue.")
    return "\n".join(lines)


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
    docs = class_lookup._documents_for(db, student_id)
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


def needs_followup(reply: str) -> bool:
    """True when the reply asks for a programme, class code or student ID."""
    text = (reply or "").strip()
    return (
        text == _NO_MATCH
        or text == _ASK_CLASS_CODE
        or text.startswith("I have the exam timetable.")
    )


def answer(db, student, message_text: str = "") -> tuple[str, str, str]:
    """Return (reply, intent, routing) with the matching exam block."""
    docs = _schedule_documents(db)
    if not docs:
        return _NO_EXAM, "exam_schedule", "exam"

    keys: list[str] = []
    if student is not None:
        try:
            # Aliases only map a programme name to class prefixes; they ignore
            # the semester, so a day-section match must use the student's own
            # class code from the class list.
            keys = timetable_lookup._candidate_keys(
                db, student, include_alias_codes=False
            )
        except Exception:  # noqa: BLE001 - fall back to asking for a programme
            keys = []
    semester = _student_semester(db, student) if student is not None else None
    prefixes = _class_prefixes(keys)

    has_day_sections = False
    for doc in docs:
        content = getattr(doc, "content", "") or ""
        sections = _final_exam_sections(content)
        if sections:
            has_day_sections = True
            matched = [s for s in sections if _section_matches(s["text"], keys)]
            if matched:
                label = _final_label(student, matched)
                return (
                    _format_final_exam(matched, label, prefixes),
                    "exam_schedule",
                    "exam",
                )
            continue

        blocks = _blocks(content)
        if not blocks:
            continue
        doc_semesters = class_lists.detect_semesters(content)
        match = _match_block(blocks, keys, semester, doc_semesters)
        if match is not None:
            block, info = match
            return _format_block(block, info), "exam_schedule", "exam"

    if not keys:
        if has_day_sections:
            return _ASK_CLASS_CODE, "exam_schedule", "exam"
        return _ask_for_programme(docs), "exam_schedule", "exam"
    if has_day_sections and not prefixes:
        # A programme name alone does not say which semester's classes to use;
        # the class code does, so ask for it instead of guessing.
        if any(key.isalpha() and 3 <= len(key) <= 6 for key in keys):
            return _ASK_CLASS_CODE, "exam_schedule", "exam"
    return _NO_MATCH, "exam_schedule", "exam"


def answer_hint(db, student, message_text: str):
    """Resolve a programme/student ID reply while an exam schedule is pending."""
    text = " ".join((message_text or "").split())
    if not text or len(text) > 80:
        return None

    id_match = _ID_RE.match(text)
    if id_match is not None:
        claimed = id_match.group(1)
        from app.services import verification

        current = (getattr(student, "id_number", None) or "").strip()
        if current == claimed and getattr(student, "otp_verified", False) is True:
            return answer(db, student)
        status, prompt = verification.start_verification(
            db, student, verification.wa_id_for(student), claimed
        )
        if status != "verified":
            student.pending_intent = "exam_schedule"
            return prompt or verification.HANDOFF, "exam_schedule", "exam"
        student.pending_intent = None
        return answer(db, student)

    if "?" in text or _HINT_QUESTION_RE.match(text):
        return None

    code_match = _CLASS_CODE_ONLY_RE.match(text)
    if code_match is not None:
        student.programme = f"{code_match.group(1)} {code_match.group(2)}"[:100]
        return answer(db, student)

    label = _best_label(text, _labels(_schedule_documents(db)))
    if label is None:
        return None
    student.programme = label[:100]
    return answer(db, student)
