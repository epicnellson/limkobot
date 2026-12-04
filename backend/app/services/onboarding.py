"""First-contact identity capture for WhatsApp students.

A brand-new number is asked once for a full name and student ID number. The
answer is stored on the student row so later messages skip the prompt. Students
may reply SKIP, in which case general questions still work and personal class
lookups ask for the ID again when needed.
"""

from __future__ import annotations

import re

from app.services import reply_engine

NEW = "new"
AWAITING_IDENTITY = "awaiting_identity"
AWAITING_NAME = "awaiting_name"
ID_ONLY = "id_only"
COMPLETE = "complete"
SKIPPED = "skipped"

_ASK = (
    "Welcome to Limkokwing University!\n\n"
    "Before we start, please reply with your full name and student ID number, "
    "for example: John Bangura 905004466.\n"
    "I use this to answer questions like \"what class am I in?\".\n\n"
    "Reply SKIP if you prefer not to share."
)
_ASK_ID = (
    "Thanks{name}. I still need your student ID number "
    "(for example 905004466). Reply SKIP to skip."
)
_ASK_NAME = (
    "Thanks, I saved your ID {student_id}. What is your full name? "
    "Reply SKIP to skip."
)
_DONE = (
    "Thanks {name}! I saved your details (ID {student_id}). "
    "You can now ask me things like \"what class am I in?\".\n\n"
    + reply_engine.MENU_HINT
)
_SKIPPED = (
    "No problem. You can ask me anything about Limkokwing, and share your "
    "student ID later if you want class details.\n\n"
    + reply_engine.MENU_HINT
)
NEED_ID = (
    "I need your student ID number to look that up. Reply with it, "
    "for example 905004466."
)

_SKIP_WORDS = {"skip", "no", "nope", "no thanks", "later", "not now", "prefer not"}
_ID_RE = re.compile(r"(?<!\d)(\d{6,15})(?!\d)")
_NOISE_RE = re.compile(
    r"(?i)\b(?:my name is|my name's|my full name is|name is|name's|"
    r"my student id is|my id number is|my id is|student id number|"
    r"student id|id number|id no\.?|registration number|reg number|"
    r"reg no\.?|student number|this is|i am|i'm|number|id|reg|and)\b"
)
_EDGE = " \t\r\n,;:-/|.*#$"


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


def step(student, message_text: str) -> tuple[str, str, str] | None:
    """Advance the onboarding state machine; return a reply or None to continue."""
    state = (getattr(student, "onboarding_state", None) or NEW).strip().lower()
    if state in (COMPLETE, SKIPPED):
        return None

    body = (message_text or "").strip()
    if is_skip(body):
        student.onboarding_state = SKIPPED
        return _reply(_SKIPPED)

    if state == AWAITING_NAME:
        name = _clean_name(body)
        if name is None:
            return _reply("Please reply with your full name, or reply SKIP.")
        student.full_name = name
        student.onboarding_state = COMPLETE
        student_id = getattr(student, "id_number", None) or ""
        return _reply(_DONE.format(name=name, student_id=student_id))

    if state == ID_ONLY:
        _, student_id = parse_identity(body)
        if not student_id:
            return _reply(NEED_ID)
        student.id_number = student_id
        student.onboarding_state = COMPLETE
        lines = [f"Thanks, I saved your student ID {student_id}."]
        if _has_real_name(getattr(student, "full_name", None)):
            lines[0] = (
                f"Thanks {student.full_name.split()[0]}, I saved your student ID "
                f"{student_id}."
            )
        lines.append(reply_engine.MENU_HINT)
        return _reply("\n\n".join(lines))

    name, student_id = parse_identity(body)
    if student_id:
        student.id_number = student_id

    if student_id and name:
        student.full_name = name
        student.onboarding_state = COMPLETE
        return _reply(_DONE.format(name=name, student_id=student_id))

    if student_id and _has_real_name(getattr(student, "full_name", None)):
        student.onboarding_state = COMPLETE
        return _reply(
            _DONE.format(name=student.full_name, student_id=student_id)
        )

    if student_id:
        student.onboarding_state = AWAITING_NAME
        return _reply(_ASK_NAME.format(student_id=student_id))

    if name and len(name.split()) >= 2:
        student.full_name = name

    if state == NEW:
        student.onboarding_state = AWAITING_IDENTITY
        return _reply(_ASK)

    student.onboarding_state = AWAITING_IDENTITY
    return _reply(_ASK_ID.format(name=_name_suffix(getattr(student, "full_name", None))))
