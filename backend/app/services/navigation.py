"""Persisted conversation navigation: back, cancel and resume.

Frames are stored in ``conversation_states.data["nav_stack"]`` as keys only
(no phone numbers, names or free text) so a tiny persisted list is enough to
re-render the previous screen or abandon an active flow safely. All writes go
through :func:`state_store.mutate` so concurrent turns cannot interleave stale
frames.
"""

from __future__ import annotations

import logging
import re

from app.services import (
    menu_service,
    onboarding,
    reply_engine,
    state_store,
    student_store,
    timing,
    verification,
)

logger = logging.getLogger(__name__)

MAX_DEPTH = 8

ROOT_TEXT = "You're at the start of the menu. Type *menu* for options."
CANCELLED_TEXT = "Cancelled. Nothing was changed."

_MENU_FRAME = {"screen": "menu", "flow": "menu", "key": None}
_ALLOWED_SCREENS = frozenset({"menu", "content", "finance", "faculty", "support"})
_SCREEN_FOR_MODE = {
    "finance": "finance",
    "faculty": "faculty",
    "support": "support",
}
_TOKEN_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

_BACK_COMMANDS = frozenset({"back", "go back", "previous"})
_CANCEL_COMMANDS = frozenset({"cancel", "stop", "never mind"})
_RESUME_COMMANDS = frozenset({"resume", "continue"})
_STRIP = " \t\r\n.!?,;:\"'"


def classify_command(message_text: str | None) -> str | None:
    """Return ``back``/``cancel``/``resume`` only for a whole-message command."""
    raw = (message_text or "").strip().lower().strip(_STRIP)
    if not raw:
        return None
    if raw in _BACK_COMMANDS:
        return "back"
    if raw in _CANCEL_COMMANDS:
        return "cancel"
    if raw in _RESUME_COMMANDS:
        return "resume"
    return None


def _clean_frame(frame) -> dict | None:
    """Validate one frame; anything resembling PII or free text is rejected."""
    if not isinstance(frame, dict):
        return None
    if set(frame) - {"screen", "flow", "key"}:
        return None
    screen = frame.get("screen")
    flow = frame.get("flow")
    key = frame.get("key")
    if not isinstance(screen, str) or screen not in _ALLOWED_SCREENS:
        return None
    if not isinstance(flow, str) or not _TOKEN_RE.fullmatch(flow):
        return None
    if key is not None and (
        not isinstance(key, str) or not _KEY_RE.fullmatch(key)
    ):
        return None
    return {"screen": screen, "flow": flow, "key": key}


def frames(state) -> list[dict]:
    """Return the validated navigation frames persisted on ``state``."""
    if state is None or not isinstance(getattr(state, "data", None), dict):
        return []
    raw = state.data.get("nav_stack")
    if not isinstance(raw, list):
        return []
    cleaned = []
    for item in raw:
        frame = _clean_frame(item)
        if frame is not None:
            cleaned.append(frame)
    return cleaned


def push(db, phone_number: str, frame: dict | None) -> dict | None:
    """Append one validated frame (dropping the oldest past MAX_DEPTH)."""
    clean = _clean_frame(frame)
    if clean is None:
        return None

    def _apply(state):
        stack = frames(state)
        if stack and stack[-1] == clean:
            return None
        stack.append(clean)
        state.data["nav_stack"] = stack[-MAX_DEPTH:]
        return clean

    return state_store.mutate(phone_number, _apply, db=db)


def _resolve_message_id(message_id: str | None) -> str | None:
    value = message_id if message_id is not None else timing.current_message_id()
    value = (value or "").strip()
    return None if value in ("", "-") else value


def _cached_reply(state) -> tuple[str, str | None, str] | None:
    cached = state.data.get("last_nav_reply") if isinstance(state.data, dict) else None
    if isinstance(cached, (list, tuple)) and len(cached) == 3:
        return (cached[0], cached[1], cached[2])
    return None


def _commit(phone_number, db, apply_fn, mid: str | None):
    def _apply(state):
        reply = apply_fn(state)
        if reply is None:
            return None
        if mid:
            state.data["last_nav_message_id"] = mid
            state.data["last_nav_reply"] = list(reply)
        return reply

    return state_store.mutate(phone_number, _apply, db=db)


def _render(db, student, frame: dict):
    if frame.get("screen") == "menu":
        return (reply_engine.welcome_text(), "menu", "menu")
    item = menu_service.item_for_key(frame.get("key"))
    if item is None:
        return None
    try:
        reply = reply_engine._menu_reply(item, student)
    except Exception:  # noqa: BLE001 - fall back to the main menu instead of failing
        logger.exception("Could not re-render navigation frame %s", frame.get("key"))
        return None
    if not reply or len(reply) < 3:
        return None
    return reply


def _handle_back(db, phone_number, student, mid: str | None):
    def _apply(state):
        stack = frames(state)
        if not stack:
            return (ROOT_TEXT, "menu", "menu")
        stack.pop()
        state.data["nav_stack"] = stack
        if not stack:
            return (reply_engine.welcome_text(), "menu", "menu")
        reply = _render(db, student, stack[-1])
        if reply is None:
            state.data["nav_stack"] = []
            return (reply_engine.welcome_text(), "menu", "menu")
        return reply

    return _commit(phone_number, db, _apply, mid)


def _is_active(state, student) -> bool:
    if state is not None:
        stack = frames(state)
        if len(stack) > 1 or any(frame["screen"] != "menu" for frame in stack):
            return True
        if state.state in (state_store.IN_FLOW, state_store.AWAITING_VERIFICATION):
            return True
    return bool(getattr(student, "pending_intent", None))


def _handle_cancel(db, phone_number, student, state, mid: str | None):
    if not _is_active(state, student):
        return None
    wa_id = verification.wa_id_for(student) if student is not None else phone_number

    def _apply(state):
        state.data["nav_stack"] = []
        if student is not None and hasattr(student, "pending_intent"):
            student.pending_intent = None
        try:
            student_store.invalidate_pending_otps(phone_number, db=db)
        except Exception:  # noqa: BLE001 - cancellation still succeeds
            logger.exception("Could not invalidate pending OTPs during cancel")
        try:
            verification.invalidate_pending(db, wa_id)
        except Exception:  # noqa: BLE001 - cancellation still succeeds
            logger.exception("Could not invalidate pending verification during cancel")
        return (CANCELLED_TEXT, "menu", "menu")

    return _commit(phone_number, db, _apply, mid)


def _resume_pending(db, student, pending: str):
    if pending == "finance":
        from app.services import finance_service

        text = finance_service.menu_reply(student, db)
        if not text:
            return None
        if text != finance_service.VERIFY_PROMPT:
            try:
                student.pending_intent = None
            except Exception:  # noqa: BLE001 - detached rows stay untouched
                pass
        return (text, "finance", "menu")
    if pending == "faculty":
        from app.services import faculty_service

        text = faculty_service.menu_reply(student)
        if not text:
            return None
        try:
            student.pending_intent = None
        except Exception:  # noqa: BLE001 - detached rows stay untouched
            pass
        return (text, "faculty", "menu")
    return onboarding._resume_pending(db, student)


def _pending_of(student) -> str:
    if student is None:
        return ""
    return str(getattr(student, "pending_intent", None) or "").strip()


def _handle_resume(db, phone_number, student, state, mid: str | None):
    if state is None:
        return None
    if not frames(state) and not _pending_of(student):
        return None

    def _apply(current):
        stack = frames(current)
        pending = _pending_of(student)
        if not stack and not pending:
            return None
        if stack and (stack[-1].get("screen") != "menu" or not pending):
            reply = _render(db, student, stack[-1])
            if reply is not None:
                return reply
        if pending:
            reply = _resume_pending(db, student, pending)
            if reply is not None:
                return reply
        if stack:
            return (reply_engine.welcome_text(), "menu", "menu")
        return None

    return _commit(phone_number, db, _apply, mid)


def handle(
    db,
    phone_number: str,
    student,
    message_text: str | None,
    *,
    message_id: str | None = None,
) -> tuple[str, str | None, str] | None:
    """Handle a navigation command. Returns a reply tuple or ``None`` to fall through."""
    command = classify_command(message_text)
    if command is None:
        return None
    mid = _resolve_message_id(message_id)
    state = state_store.get(phone_number, db=db)
    if mid and state is not None and state.data.get("last_nav_message_id") == mid:
        return _cached_reply(state)

    if command == "back":
        result = _handle_back(db, phone_number, student, mid)
    elif command == "cancel":
        result = _handle_cancel(db, phone_number, student, state, mid)
    else:
        result = _handle_resume(db, phone_number, student, state, mid)

    if result is None and mid:
        current = state_store.get(phone_number, db=db)
        if current is not None and current.data.get("last_nav_message_id") == mid:
            return _cached_reply(current)
    return result


def _menu_marker(db, phone_number: str) -> None:
    def _apply(state):
        if frames(state) == [_MENU_FRAME]:
            return None
        state.data["nav_stack"] = [dict(_MENU_FRAME)]
        return True

    state_store.mutate(phone_number, _apply, db=db)


def record_turn(db, phone_number: str, message_text: str | None, reply) -> None:
    """Persist navigation frames after a menu reply (best-effort)."""
    try:
        if not reply or len(reply) < 3:
            return
        _text, intent, routing = reply[0], reply[1], reply[2]
        if str(routing or "").strip().lower() != "menu":
            return
        if classify_command(message_text):
            return
        raw = (message_text or "").strip()
        option = reply_engine._menu_option(raw.lower())
        if option is not None:
            key = option.get("key")
            screen = _SCREEN_FOR_MODE.get(option.get("mode"), "content")
            push(
                db,
                phone_number,
                {"screen": screen, "flow": screen, "key": key},
            )
            return
        if reply_engine.is_menu_request(raw) or str(intent or "").lower() in (
            "menu",
            "welcome",
        ):
            _menu_marker(db, phone_number)
    except Exception:  # noqa: BLE001 - navigation must never break a reply
        logger.exception("Could not record navigation frames")
