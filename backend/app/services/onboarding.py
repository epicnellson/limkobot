"""Identity capture for WhatsApp students.

The bot no longer blocks first contact with a name/ID form. A new number gets
the menu-style welcome and all public questions are answered immediately.
Identity is collected only when a personal question needs it: class and
timetable lookups ask for the student ID, and the answer is stored on the
student row so later messages skip the prompt. Students may reply SKIP.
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

_DONE = (
    "Thanks {name}! I saved your details (ID {student_id}). "
    "You can now ask me things like \"what class am I in?\".\n\n"
    + reply_engine.MENU_HINT
)
_SAVED_ID = (
    "Thanks{suffix}, I saved your student ID {student_id}.\n\n"
    + reply_engine.MENU_HINT
)
_SAVED_NAME = (
    "Thanks{suffix}, I saved your name. Share your student ID "
    "(for example 905004466) whenever you want class details.\n\n"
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


def step(student, message_text: str) -> tuple[str, str, str] | None:
    """Advance identity capture; return a reply or None to continue.

    A new student is never prompted. Identity is saved only when they volunteer
    it or when a personal lookup has set ``ID_ONLY``/``AWAITING_NAME``.
    """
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
        return _reply(
            _DONE.format(name=name, student_id=getattr(student, "id_number", None) or "")
        )

    if state == ID_ONLY:
        _, student_id = parse_identity(body)
        if not student_id:
            return _reply(NEED_ID)
        student.id_number = student_id
        student.onboarding_state = COMPLETE
        if _has_real_name(getattr(student, "full_name", None)):
            return _reply(
                _DONE.format(name=student.full_name, student_id=student_id)
            )
        return _reply(
            _SAVED_ID.format(
                suffix=_name_suffix(getattr(student, "full_name", None)),
                student_id=student_id,
            )
        )

    name, student_id = parse_identity(body)

    if student_id:
        volunteered = _bare_id(body) or _strong_identity_signal(body, name)
        if state == NEW and not volunteered:
            return None
        student.id_number = student_id
        if name:
            student.full_name = name
        student.onboarding_state = COMPLETE
        if _has_real_name(getattr(student, "full_name", None)):
            return _reply(
                _DONE.format(name=student.full_name, student_id=student_id)
            )
        return _reply(
            _SAVED_ID.format(
                suffix=_name_suffix(getattr(student, "full_name", None)),
                student_id=student_id,
            )
        )

    # A new student may volunteer their name without an ID; save it so later
    # personal questions can use it. Only clear introductions count, so a
    # greeting like "Hi again" is never stored as a name.
    if state == NEW and name and _volunteered_name(body, name):
        student.full_name = name
        student.onboarding_state = COMPLETE
        return _reply(_SAVED_NAME.format(suffix=_name_suffix(name)))

    # Legacy prompt still awaiting an answer. A name alone is saved, and the ID
    # can be supplied later when a personal lookup asks for it.
    if state == AWAITING_IDENTITY and name and len(name.split()) >= 2:
        student.full_name = name
        student.onboarding_state = COMPLETE
        return _reply(
            _SAVED_NAME.format(suffix=_name_suffix(name))
        )

    return None
