"""Identity capture for WhatsApp students.

The bot no longer blocks first contact with a name/ID form. A new number gets
the menu-style welcome and all public questions are answered immediately.
Identity is collected only when a personal question needs it: class and
timetable lookups ask for the student ID, and the answer is stored on the
student row so later messages skip the prompt. Students may reply SKIP.

A student ID is trusted only after verification (see ``verification``): a code
is sent to the number on file, or the ID is confirmed automatically when the
sender's number matches it. Nothing about the student is revealed before that.
"""

from __future__ import annotations

import re

from app.services.reply_format import FLOW_END_TEXT

NEW = "new"
AWAITING_IDENTITY = "awaiting_identity"
AWAITING_NAME = "awaiting_name"
ID_ONLY = "id_only"
COMPLETE = "complete"
SKIPPED = "skipped"

_DONE = (
    "Thanks {name}! I verified your student ID {student_id}. "
    "You can now ask me things like \"what class am I in?\"."
)
_SAVED_ID = "Thanks{suffix}, I verified your student ID {student_id}."
_SAVED_NAME = (
    "Thanks{suffix}, I saved your name. Share your student ID "
    "(for example 905004466) whenever you want class details."
)
_SKIPPED = (
    "No problem. You can ask me anything about Limkokwing, and share your "
    "student ID later if you want class details.\n\n" + FLOW_END_TEXT
)
NEED_ID = (
    "I need your student ID number to look that up. Reply with it, "
    "for example 905004466."
)
_SAVED_NOT_FOUND = (
    "Thanks{suffix}, I verified your student ID {student_id}. I could not find "
    "it in the class lists I have right now, so I cannot confirm your class "
    "yet. Please check the number, or ask a staff member to update the list. "
    "In the meantime, tell me your programme and semester and I can still help "
    "with your timetable."
)
_ID_ALREADY_SAVED = (
    "Your student ID {student_id} is already saved. Ask me \"what class am I "
    "in?\" or \"what is my timetable?\" and I will look it up."
)

_SKIP_WORDS = {"skip", "no", "nope", "no thanks", "later", "not now", "prefer not"}
_ID_RE = re.compile(r"(?<!\d)(\d{5,15})(?!\d)")
_NOISE_RE = re.compile(
    r"(?i)\b(?:my name is|my name's|my full name is|name is|name's|"
    r"my student id is|my id number is|my id is|student id number|"
    r"student id|id number|id no\.?|registration number|reg number|"
    r"reg no\.?|student number|this is|i am|i'm|number|id|reg|and)\b"
)
_EDGE = " \t\r\n,;:-/|.*#$()[]{}?!'\""
_QUESTION_START = re.compile(
    r"^(what|who|where|when|why|how|do|does|did|can|could|is|are|will|would|should|may)\b"
)
_NOT_A_NAME = frozenset(
    {
        "hi",
        "hello",
        "hey",
        "fine",
        "good",
        "well",
        "okay",
        "ok",
        "sure",
        "sorry",
        "please",
        "thanks",
        "thank",
        "not",
        "here",
        "there",
        "question",
        "calling",
        "asking",
        "interested",
        "looking",
        "trying",
    }
)


def _clean_name(value: str) -> str | None:
    text = _NOISE_RE.sub(" ", value or "")
    text = " ".join(text.split()).strip(_EDGE)
    if len(text) < 2 or len(text) > 150:
        return None
    letters = sum(character.isalpha() for character in text)
    if letters < 2 or any(character.isdigit() for character in text):
        return None
    return text


def parse_identity(text: str) -> tuple[str | None, str | None]:
    """Split free text into (full name, student ID number)."""
    body = (text or "").strip()
    match = _ID_RE.search(body)
    student_id = match.group(1) if match else None
    remainder = body
    if match is not None:
        remainder = body[: match.start()] + " " + body[match.end():]
    return _clean_name(remainder), student_id


def is_skip(text: str) -> bool:
    return (text or "").strip().lower().strip(" .!") in _SKIP_WORDS


def _has_real_name(value: str | None) -> bool:
    text = (value or "").strip()
    return bool(text) and not text.lower().startswith("whatsapp ")


def _name_suffix(full_name: str | None) -> str:
    if not _has_real_name(full_name):
        return ""
    return ", " + full_name.split()[0]


def _reply(text: str) -> tuple[str, str, str]:
    return text, "onboarding", "onboarding"


_QUESTION_WORDS = frozenset(
    {
        "class",
        "semester",
        "fee",
        "fees",
        "exam",
        "timetable",
        "programme",
        "program",
        "course",
        "registration",
        "register",
        "result",
        "results",
    }
)


def _looks_like_question(body: str) -> bool:
    """True when the text asks something instead of stating a name."""
    lowered = (body or "").strip().lower()
    if _QUESTION_START.match(lowered):
        return True
    return any(
        re.search(rf"\b{re.escape(word)}\b", lowered) for word in _QUESTION_WORDS
    )


def _resolve(db, student) -> dict | None:
    """Fill name/programme from the class list after an ID is saved."""
    if db is None:
        return None
    from app.services import class_lookup

    return class_lookup.resolve_identity(db, student)


def _saved_reply(student, student_id: str) -> tuple[str, str, str]:
    if _has_real_name(getattr(student, "full_name", None)):
        return _reply(
            _DONE.format(name=student.full_name, student_id=student_id)
            + "\n\n" + FLOW_END_TEXT
        )
    return _reply(
        _SAVED_ID.format(
            suffix=_name_suffix(getattr(student, "full_name", None)),
            student_id=student_id,
        )
        + "\n\n" + FLOW_END_TEXT
    )


def _saved_not_found(student, student_id: str) -> tuple[str, str, str]:
    return _reply(
        _SAVED_NOT_FOUND.format(
            suffix=_name_suffix(getattr(student, "full_name", None)),
            student_id=student_id,
        )
    )


def _sender_id(student) -> str:
    return str(
        getattr(student, "wa_id", None)
        or getattr(student, "phone_number", None)
        or ""
    ).strip()


def _claim_reply(db, student, student_id: str) -> tuple[str, str, str] | None:
    """Ask ``verification`` to confirm the ID; a reply means it is not yet done."""
    from app.services import verification

    status, reply = verification.start_verification(
        db, student, _sender_id(student), student_id
    )
    if status == "verified":
        return None
    return _reply(reply or verification.HANDOFF)


def _handle_code(db, student, body: str) -> tuple[str, str, str] | None:
    from app.services import verification

    status, reply = verification.verify_code(db, student, _sender_id(student), body)
    if status == "verified":
        return _finish_verified(
            db, student, (getattr(student, "id_number", None) or "").strip()
        )
    if status == "no_code":
        return None
    return _reply(reply or verification.INVALID_CODE)


def _is_bare_code(body: str) -> bool:
    return body.isdigit() and len(body) == 6


def _confirmation_text(student, student_id: str) -> str:
    if _has_real_name(getattr(student, "full_name", None)):
        return _DONE.format(name=student.full_name, student_id=student_id)
    return _SAVED_ID.format(
        suffix=_name_suffix(getattr(student, "full_name", None)),
        student_id=student_id,
    )


def _finish_verified(db, student, student_id: str) -> tuple[str, str, str]:
    """Mark the ID verified and answer the pending personal question if any."""
    student.onboarding_state = COMPLETE
    resolved = _resolve(db, student)
    resumed = _resume_pending(db, student)
    if resumed is not None:
        return (
            _confirmation_text(student, student_id) + "\n\n" + resumed[0],
            resumed[1],
            resumed[2],
        )
    if db is not None and resolved is None:
        return _saved_not_found(student, student_id)
    return _saved_reply(student, student_id)


def _resume_pending(db, student) -> tuple[str, str, str] | None:
    """Answer the personal question that asked for the ID, now that it is saved."""
    pending = (getattr(student, "pending_intent", None) or "").strip()
    if not pending:
        return None
    if pending == "class_lookup" and db is not None:
        from app.services import class_lookup

        answer = class_lookup.answer(db, student)
        if answer is not None:
            return answer
    if pending in ("timetable_lookup", "timetable") and db is not None:
        from app.services import timetable_lookup

        answer = timetable_lookup.answer(db, student)
        if answer is not None:
            student.pending_intent = None
            return answer
    if pending == "exam_schedule" and db is not None:
        from app.services import exam_lookup

        answer = exam_lookup.answer(db, student)
        if answer is not None:
            student.pending_intent = None
            return answer
    if pending == "finance" and db is not None:
        from app.services import finance_service

        answer = finance_service.resume_reply(db, student)
        if answer is not None:
            return answer
    if pending == "faculty" and db is not None:
        from app.services import faculty_service

        answer = faculty_service.resume_reply(db, student)
        if answer is not None:
            return answer
    return None


def _bare_id(body: str) -> bool:
    """True when the message is essentially just a student ID number."""
    match = _ID_RE.search(body)
    if match is None:
        return False
    remainder = body[: match.start()] + " " + body[match.end():]
    return not _NOISE_RE.sub(" ", remainder).strip(_EDGE)


_IDENTITY_CUES = (
    "my name",
    "name is",
    "student id",
    "my id",
    "id number",
    "i am",
    "i'm",
    "this is",
    "reg number",
    "registration number",
)


def _strong_identity_signal(body: str, name: str | None) -> bool:
    """Avoid treating a phone number inside a sentence as an identity."""
    lowered = body.lower()
    if any(cue in lowered for cue in _IDENTITY_CUES):
        return True
    tokens = (name or "").split()
    return bool(tokens) and 1 < len(tokens) <= 4 and all(
        token[:1].isupper() for token in tokens
    )


def _volunteered_name(body: str, name: str | None) -> bool:
    """True when a name-only message clearly introduces a person's name."""
    tokens = (name or "").split()
    if not 1 <= len(tokens) <= 4:
        return False
    if _QUESTION_START.match((body or "").strip().lower()):
        return False
    if any(token.lower().strip(".,!?") in _NOT_A_NAME for token in tokens):
        return False
    lowered = (body or "").lower()
    if any(cue in lowered for cue in ("my name", "name is", "full name", "call me")):
        return True
    capitalized = all(token[:1].isupper() for token in tokens)
    if ("i am" in lowered or "i'm" in lowered) and capitalized:
        return True
    return len(tokens) >= 2 and capitalized


_ID_CUES = (
    "my name",
    "name is",
    "student id",
    "my id",
    "id number",
    "id no",
    "i am",
    "i'm",
    "this is",
    "reg number",
    "reg no",
    "registration number",
    "student number",
)


def _has_id_cue(body: str) -> bool:
    lowered = (body or "").lower()
    return any(cue in lowered for cue in _ID_CUES)


def _correction_reply(db, student, body: str) -> tuple[str, str, str] | None:
    """A saved student may send a corrected ID later to fix their record."""
    current = (getattr(student, "id_number", None) or "").strip()
    name, student_id = parse_identity(body)
    if not student_id:
        return None
    if student_id == current:
        if _looks_like_question(body):
            return None
        _resolve(db, student)
        resumed = _resume_pending(db, student)
        if resumed is not None:
            return resumed
        return _reply(_ID_ALREADY_SAVED.format(student_id=student_id))
    if _bare_id(body):
        # A bare 5-6 digit number is more likely a fee amount than an ID.
        if not 7 <= len(student_id) <= 12:
            return None
    elif not _has_id_cue(body):
        return None
    if (
        name
        and not _has_real_name(getattr(student, "full_name", None))
        and _volunteered_name(body, name)
    ):
        student.full_name = name
    blocked = _claim_reply(db, student, student_id)
    if blocked is not None:
        return blocked
    return _finish_verified(db, student, student_id)


def step(student, message_text: str, db=None) -> tuple[str, str, str] | None:
    """Advance identity capture; return a reply or None to continue.

    A new student is never prompted. Identity is saved only when they volunteer
    it or when a personal lookup has set ``ID_ONLY``/``AWAITING_NAME``. ``db`` is
    optional: when supplied, a captured ID is resolved against the class list so
    the reply can use the student's real name, and a pending personal question
    is answered immediately.
    """
    state = (getattr(student, "onboarding_state", None) or NEW).strip().lower()
    body = (message_text or "").strip()
    if _is_bare_code(body):
        # A 6-digit reply is a verification code, never a student ID. When no
        # code is active let the normal reply path handle the message.
        return _handle_code(db, student, body)
    if state == SKIPPED:
        return None
    if state == COMPLETE:
        return _correction_reply(db, student, body)

    if is_skip(body):
        student.onboarding_state = SKIPPED
        return _reply(_SKIPPED)

    if state == AWAITING_NAME:
        name = _clean_name(body)
        if name is None or _looks_like_question(body):
            return _reply(
                "Please reply with your full name (for example, Moses Bangura), "
                "or reply SKIP."
            )
        student.full_name = name
        student.onboarding_state = COMPLETE
        return _reply(
            _SAVED_NAME.format(suffix=_name_suffix(name))
            + "\n\n" + FLOW_END_TEXT
        )

    if state == ID_ONLY:
        _, student_id = parse_identity(body)
        if not student_id:
            # A real question while we wait for an ID should be answered, not
            # swallowed by another "send your student ID" prompt.
            if _looks_like_question(body):
                return None
            return _reply(NEED_ID)
        blocked = _claim_reply(db, student, student_id)
        if blocked is not None:
            return blocked
        return _finish_verified(db, student, student_id)

    name, student_id = parse_identity(body)

    if student_id:
        volunteered = _bare_id(body) or _strong_identity_signal(body, name)
        if state == NEW and not volunteered:
            return None
        if name:
            student.full_name = name
        blocked = _claim_reply(db, student, student_id)
        if blocked is not None:
            return blocked
        return _finish_verified(db, student, student_id)

    # A new student may volunteer their name without an ID; save it so later
    # personal questions can use it. Only clear introductions count, so a
    # greeting like "Hi again" is never stored as a name.
    pending = (getattr(student, "pending_intent", None) or "").strip()
    if (
        state == NEW
        and name
        and _volunteered_name(body, name)
        and pending != "exam_schedule"
    ):
        student.full_name = name
        student.onboarding_state = COMPLETE
        return _reply(
            _SAVED_NAME.format(suffix=_name_suffix(name))
            + "\n\n" + FLOW_END_TEXT
        )

    # Legacy prompt still awaiting an answer. A name alone is saved, and the ID
    # can be supplied later when a personal lookup asks for it.
    if state == AWAITING_IDENTITY and name and len(name.split()) >= 2:
        student.full_name = name
        student.onboarding_state = COMPLETE
        return _reply(
            _SAVED_NAME.format(suffix=_name_suffix(name))
            + "\n\n" + FLOW_END_TEXT
        )

    return None
