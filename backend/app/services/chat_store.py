"""Database-backed conversation store for WhatsApp messages.

Persists students, users, conversations, messages, conversation logs and
sentiment flags so the dashboard reflects live activity. Falls back to the
in-memory stub store when no database is configured or a write fails, so a
student still receives a reply.
"""

import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import (
    Conversation,
    ConversationLog,
    Message,
    SentimentFlag,
    Student,
    User,
)
from app.services import (
    class_lookup,
    exam_lookup,
    media_service,
    navigation,
    onboarding,
    reply_engine,
    reply_format,
    sentiment,
    state_store,
    structured_info,
    memory_store,
    timetable_lookup,
)
from app.services.privacy import mask_phone

logger = logging.getLogger(__name__)

# Postgres rejects NUL and other C0 control bytes in text columns. Strip them
# before persisting so one odd WhatsApp payload cannot lose the whole exchange.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
MAX_STORED_TEXT_CHARS = 4096

_known_numbers: set[str] = set()
_known_lock = threading.Lock()


def clean_text(value: str | None, limit: int = MAX_STORED_TEXT_CHARS) -> str:
    """Return text safe for Postgres, keeping newlines and tabs."""
    return _CONTROL_CHARS.sub("", value or "")[:limit]


# Topic memory for the no-database fallback path. The database path reads the
# last bot intent from the messages table instead.
_last_intents: dict[str, str] = {}
_last_intents_lock = threading.Lock()
CONTEXT_TTL_MINUTES = 30

_NAME_QUESTIONS = (
    "what is my name",
    "what's my name",
    "whats my name",
    "do you know my name",
    "who am i",
    "what am i called",
    "remember my name",
)
_PROGRAMME_QUESTIONS = (
    "what programme am i",
    "what program am i",
    "what course am i",
    "what do i study",
    "what course do i study",
    "which course do i study",
    "what programme do i study",
    "what program do i study",
    "which programme am i",
    "which program am i",
    "which course am i",
    "where do i study",
)

_PROGRAMME_CAPTURE = re.compile(
    r"\b(?:i\s+(?:am\s+)?study(?:ing)?|i(?:'m|\s+am)\s+(?:doing|studying)|"
    r"my\s+(?:programme|program)\s+is)\s+(.+)",
    re.IGNORECASE,
)


def _capture_programme(student, message_text: str) -> None:
    """Remember a programme the student volunteers, e.g. "I study Software Engineering"."""
    if (getattr(student, "programme", None) or "").strip():
        return
    match = _PROGRAMME_CAPTURE.search(message_text or "")
    if not match:
        return
    candidate = re.split(
        r"\s+(?:at|in)\s+limkokwing", match.group(1), flags=re.IGNORECASE
    )[0]
    candidate = candidate.strip(" \t.,!?:;")
    words = candidate.split()
    if 2 <= len(words) <= 12 and not any(char.isdigit() for char in candidate):
        student.programme = candidate


def database_available() -> bool:
    return SessionLocal is not None


def _menu_allowed(db: Session | None, phone_number: str) -> bool:
    """Show the full menu only for a new sender or an expired session."""
    try:
        return state_store.get(phone_number, db=db) is None
    except Exception:  # noqa: BLE001 - state must never block a reply
        return True


def _fallback_misses(db: Session | None, phone_number: str) -> int:
    """Count consecutive questions the bot could not answer."""
    try:
        session = state_store.get(phone_number, db=db)
        if session is None:
            return 0
        return int((session.data or {}).get("fallback_misses", 0) or 0)
    except Exception:  # noqa: BLE001 - state must never block a reply
        return 0


def _set_fallback_misses(
    db: Session | None, phone_number: str, count: int
) -> None:
    try:
        state_store.save(
            phone_number,
            data={"fallback_misses": max(int(count), 0)},
            db=db,
        )
    except Exception:  # noqa: BLE001 - state must never block a reply
        logger.exception("Could not update fallback count for %s", mask_phone(phone_number))


def _apply_fallback_chain(
    db: Session | None,
    phone_number: str,
    reply: tuple[str, str | None, str],
) -> tuple[str, str | None, str]:
    """Clarify once, then offer support after two consecutive misses."""
    if reply[1] is not None or not reply_engine.is_generic_fallback(reply[0]):
        if _fallback_misses(db, phone_number):
            _set_fallback_misses(db, phone_number, 0)
        return reply
    previous = _fallback_misses(db, phone_number)
    _set_fallback_misses(db, phone_number, previous + 1)
    return reply_engine.fallback_chain_reply(previous)


def _cached_intent(phone_number: str) -> str | None:
    with _last_intents_lock:
        return _last_intents.get(phone_number)


def _track_intent(phone_number: str, intent: str | None, routing: str) -> None:
    if intent in reply_engine.CONTEXT_INTENTS:
        with _last_intents_lock:
            _last_intents[phone_number] = intent
    elif routing == "followup":
        with _last_intents_lock:
            _last_intents.pop(phone_number, None)


def _last_intent(db: Session, phone_number: str) -> str | None:
    """Most recent topic intent for a phone number, within the context window."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=CONTEXT_TTL_MINUTES)
    row = (
        db.query(Message.intent)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .join(User, Conversation.user_id == User.id)
        .filter(
            User.phone == phone_number,
            Message.sender == "bot",
            Message.intent.in_(tuple(reply_engine.CONTEXT_INTENTS)),
            Message.created_at >= cutoff,
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .first()
    )
    return row[0] if row is not None else None


HISTORY_MESSAGE_LIMIT = 6
HISTORY_MESSAGE_CHARS = 400
HISTORY_TOTAL_CHARS = 1600


def _recent_history(
    db: Session, phone_number: str, limit: int = HISTORY_MESSAGE_LIMIT
) -> str | None:
    """Plain-text transcript of recent messages, oldest first, for LLM prompts."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=CONTEXT_TTL_MINUTES)
    rows = (
        db.query(Message.sender, Message.body)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .join(User, Conversation.user_id == User.id)
        .filter(
            User.phone == phone_number,
            Message.sender.in_(("user", "bot")),
            Message.created_at >= cutoff,
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(max(1, limit))
        .all()
    )
    lines: list[str] = []
    used = 0
    for sender, body in rows:
        text = " ".join((body or "").split())[:HISTORY_MESSAGE_CHARS]
        if not text:
            continue
        speaker = "Student" if sender == "user" else "LimkoBot"
        line = f"{speaker}: {text}"
        if lines and used + len(line) + 1 > HISTORY_TOTAL_CHARS:
            break
        lines.append(line)
        used += len(line) + 1
    lines.reverse()
    return "\n".join(lines) or None


def _personal_reply(
    db: Session, student, message_text: str, last_intent: str | None = None
) -> tuple[str, str, str] | None:
    """Name/programme recall, then exams, timetable, then class/semester lists.

    Always returns a ``(reply, intent, routing)`` triple (or None) so callers
    never have to guess whether a plain string or a tuple came back. Returning
    a bare string here used to be wrapped again by the call sites, which leaked
    ``("You are in ...", "class_lookup", "class")`` to students as literal text.
    """
    low = " ".join((message_text or "").lower().split())
    class_lookup.ensure_identity(db, student)
    corrected = class_lookup.apply_correction(db, student, message_text)
    if corrected is not None:
        return corrected
    pending = (getattr(student, "pending_intent", None) or "").strip()
    if pending == "timetable_lookup" and not timetable_lookup.is_timetable_question(
        message_text
    ):
        # Do not swallow a fresh personal question while a timetable is pending.
        is_new_question = (
            class_lookup.is_class_question(message_text)
            or any(phrase in low for phrase in _NAME_QUESTIONS)
            or any(phrase in low for phrase in _PROGRAMME_QUESTIONS)
        )
        if not is_new_question:
            # The bot asked for a programme/semester after an unknown ID. Use the
            # reply as timetable context instead of treating it as a new question.
            recovered = timetable_lookup.answer_from_text(db, student, message_text)
            if recovered is not None:
                student.pending_intent = None
                return recovered
            looks_like_answer = bool(re.search(r"\d", message_text)) or any(
                day.lower() in low
                for day in (
                    "monday",
                    "tuesday",
                    "wednesday",
                    "thursday",
                    "friday",
                    "saturday",
                    "today",
                    "tomorrow",
                )
            )
            if looks_like_answer and len(low.split()) <= 8:
                return timetable_lookup.ASK_PROGRAMME, "timetable", "timetable"
            student.pending_intent = None
    full_name = (getattr(student, "full_name", None) or "").strip()
    if any(phrase in low for phrase in _NAME_QUESTIONS):
        if full_name and not full_name.lower().startswith("whatsapp "):
            student_id = (getattr(student, "id_number", None) or "").strip()
            if student_id and getattr(student, "otp_verified", False) is not True:
                from app.services import verification

                status, prompt = verification.start_verification(
                    db, student, verification.wa_id_for(student), student_id
                )
                if status != "verified":
                    return (
                        prompt or verification.HANDOFF,
                        "personal",
                        "personal",
                    )
            return (
                f"Your name is {full_name.split()[0]}.\n\n"
                + reply_engine.FLOW_END_TEXT,
                "personal",
                "personal",
            )
        student.onboarding_state = onboarding.AWAITING_NAME
        return (
            "I don't have your name saved yet. Tell me your name (for example, "
            "Moses Bangura) and I'll remember it, or reply SKIP.",
            "personal",
            "personal",
        )
    programme = (getattr(student, "programme", None) or "").strip()
    if programme and any(phrase in low for phrase in _PROGRAMME_QUESTIONS):
        return (
            f"You are studying {programme}.\n\n" + reply_engine.FLOW_END_TEXT,
            "personal",
            "personal",
        )
    if reply_engine.is_registration_form_question(message_text):
        return (
            reply_engine.registration_form_reply(student),
            "registration",
            "registration",
        )

    from app.services import faculty_service

    faculty_reply = faculty_service.question_reply(db, message_text, student)
    if faculty_reply is not None:
        return faculty_reply

    if last_intent == "exam_schedule":
        hinted = exam_lookup.answer_hint(db, student, message_text)
        if hinted is not None:
            return hinted
    if exam_lookup.is_exam_question(message_text) or (
        reply_engine.menu_intent(message_text) == "exam_schedule"
    ):
        reply = exam_lookup.answer(db, student, message_text)
        if exam_lookup.needs_followup(reply[0]):
            student.pending_intent = "exam_schedule"
        elif getattr(student, "pending_intent", None) == "exam_schedule":
            student.pending_intent = None
        return reply

    if timetable_lookup.is_timetable_question(message_text):
        reply = timetable_lookup.answer(db, student, message_text)
        if reply is not None:
            return reply
        # No programme yet. Ask for the ID, or for a programme/semester when an
        # ID is known but was not found in a class list, and remember the
        # question so the next useful answer completes it.
        student.pending_intent = "timetable_lookup"
        if (
            (getattr(student, "id_number", None) or "").strip()
            and getattr(student, "otp_verified", False) is True
        ):
            return timetable_lookup.ASK_PROGRAMME, "timetable", "timetable"
        student.onboarding_state = onboarding.ID_ONLY
        return onboarding.NEED_ID, "timetable", "timetable"
    if class_lookup.is_class_question(message_text):
        return class_lookup.answer(db, student)
    return None


def _structured_reply(db: Session, student, message_text: str, last_intent: str | None = None):
    """Grounded fee/programme answer, personalised when the programme is known."""
    if last_intent == "programmes" and structured_info.is_more_programmes_request(
        message_text
    ):
        return reply_engine.NO_MORE_PROGRAMMES_TEXT, "programmes", "followup"

    wants_fee = structured_info.is_fee_query(message_text)
    wants_programme = structured_info.is_programme_query(message_text)
    if not wants_fee and not wants_programme:
        return None

    # A verified student ID lets us resolve their programme from the class
    # list first, so a bare "how much are my fees?" returns only their tier.
    if (
        wants_fee
        and student.id_number
        and not student.programme
        and getattr(student, "otp_verified", False) is True
    ):
        class_lookup.answer(db, student)

    reply = structured_info.answer(db, message_text, programme=student.programme)
    if reply is None:
        return None
    intent = "fees" if wants_fee else "programmes"
    return reply, intent, "structured"


def quick_reply(phone_number: str, message_text: str) -> tuple[str, str | None, str]:
    """Answer without waiting on database writes so the student is served fast."""
    last_intent = _cached_intent(phone_number)
    if database_available():
        db_result = _database_quick_reply(phone_number, message_text)
        if db_result is not None:
            reply, last_intent = db_result
            if reply is not None:
                _track_intent(phone_number, reply[1], reply[2])
                return reply
        else:
            # The database is configured but the personal lookup failed. Do not
            # fall through to the LLM: it would invent identity confirmations
            # instead of saying records are temporarily unavailable.
            return (
                "I could not reach student records just now. Please try again in "
                "a moment.\n\n" + reply_engine.FLOW_END_TEXT,
                None,
                "error",
            )

    reply = navigation.handle(None, phone_number, None, message_text)
    if reply is None:
        reply = reply_engine.select_reply(
            message_text,
            last_intent,
            show_menu=_menu_allowed(None, phone_number),
        )
        reply = _apply_fallback_chain(None, phone_number, reply)
    _track_intent(phone_number, reply[1], reply[2])
    _remember_turn(None, phone_number, reply, message_text=message_text)
    return reply


_LAST_DOCUMENTS_KEY = "last_document_ids"
_LAST_DOCUMENTS_LIMIT = 5


def _last_document_ids(phone_number: str) -> list[str]:
    try:
        state = state_store.get(phone_number)
    except Exception:  # noqa: BLE001 - memory must never break a reply
        logger.exception("Could not read last documents for %s", mask_phone(phone_number))
        return []
    data = getattr(state, "data", None) if state is not None else None
    raw = data.get(_LAST_DOCUMENTS_KEY) if isinstance(data, dict) else None
    if not isinstance(raw, (list, tuple)):
        return []
    seen: list[str] = []
    for item in raw:
        if item is None:
            continue
        key = str(item)
        if key and key not in seen:
            seen.append(key)
    return seen[:_LAST_DOCUMENTS_LIMIT]


def _remember_last_documents(phone_number: str, sources) -> None:
    document_ids: list[str] = []
    for source in sources or ():
        document_id = getattr(source, "document_id", None)
        if document_id is None:
            continue
        key = str(document_id)
        if key and key not in document_ids:
            document_ids.append(key)
    if not document_ids:
        return
    try:
        state_store.save(
            phone_number,
            data={_LAST_DOCUMENTS_KEY: document_ids[:_LAST_DOCUMENTS_LIMIT]},
        )
    except Exception:  # noqa: BLE001 - memory must never break a reply
        logger.exception(
            "Could not remember cited documents for %s", mask_phone(phone_number)
        )


def _documents_have_media(
    document_ids: list[str], preferred_kind: str | None = None
) -> bool:
    if not document_ids or not media_service.is_configured() or SessionLocal is None:
        return False
    db = None
    try:
        db = SessionLocal()
        sources = [
            reply_engine.ReplySource(document_id=document_id, score=1.0)
            for document_id in document_ids
        ]
        return bool(
            media_service.select_attachments(
                db, sources=sources, limit=1, preferred_kind=preferred_kind
            )
        )
    except Exception:  # noqa: BLE001 - fall back to the normal reply path
        logger.exception("Could not check attachments for cited documents")
        return False
    finally:
        if db is not None:
            db.close()


def _file_request_result(phone_number: str, message_text: str):
    """Reply with the original of the last cited document when asked for it."""
    if not reply_engine.is_file_request(message_text):
        return None
    document_ids = _last_document_ids(phone_number)
    if not document_ids:
        return None
    preferred_kind = reply_engine.preferred_kind_for(message_text)
    if not _documents_have_media(document_ids, preferred_kind):
        return None
    return reply_engine.ReplyResult(
        text="Here is the file you asked for.",
        intent="file_request",
        routing="file",
        sources=tuple(
            reply_engine.ReplySource(document_id=document_id, score=1.0)
            for document_id in document_ids
        ),
        preferred_kind=preferred_kind,
    )


def quick_reply_result(phone_number: str, message_text: str):
    """Like :func:`quick_reply` but returns a ReplyResult with attachment metadata."""
    reply_engine.clear_last_sources()
    timetable_lookup.clear_last_slots()
    file_result = _file_request_result(phone_number, message_text)
    if file_result is not None:
        return file_result
    reply, intent, routing = quick_reply(phone_number, message_text)
    sources = reply_engine.sources_for_routing(routing)
    _remember_last_documents(phone_number, sources)
    return reply_engine.ReplyResult(
        text=reply,
        intent=intent,
        routing=routing,
        sources=sources,
        menu_key=reply_engine.menu_key_for(message_text) if routing == "menu" else None,
        timetable_slots=(
            tuple(timetable_lookup.last_slots()) if routing == "timetable" else ()
        ),
    )


def _remember_turn(
    db: Session | None,
    phone_number: str,
    reply: tuple[str, str | None, str],
    student=None,
    new_student: bool = False,
    message_text: str | None = None,
) -> None:
    """Persist the durable conversation state for this reply (best-effort)."""
    try:
        is_welcome = new_student or reply_engine.is_full_welcome(reply[0])
        target = state_store.state_for_turn(
            reply, student=student, new_student=is_welcome
        )
        current = state_store.get(phone_number, db=db)
        if current is not None and target in (
            state_store.IN_FLOW,
            state_store.FREE_CHAT,
        ):
            if current.state in (
                state_store.AWAITING_VERIFICATION,
                state_store.HUMAN_HANDOFF,
            ):
                target = current.state
        state_store.save(
            phone_number, state=target, data={"last_intent": reply[1]}, db=db
        )
        if message_text is not None:
            navigation.record_turn(db, phone_number, message_text, reply)
    except Exception:  # noqa: BLE001 - state must never break a reply
        logger.exception("Could not persist conversation state for %s", mask_phone(phone_number))


def _remember_unanswered(db: Session, phone_number: str, question: str) -> None:
    """Keep the question that missed the knowledge base so "yes" can ticket it."""
    try:
        user, _ = _get_or_create_user(db, phone_number)
        conversation = _active_conversation(db, user)
        metadata = dict(conversation.metadata_ or {})
        metadata["pending_question"] = clean_text(question, 1000)
        conversation.metadata_ = metadata
    except Exception:  # noqa: BLE001 - losing the offer must not break the reply
        logger.exception("Could not remember unanswered question for %s", mask_phone(phone_number))


def _pop_unanswered(db: Session, phone_number: str) -> str | None:
    try:
        user = db.query(User).filter(User.phone == phone_number).one_or_none()
    except Exception:  # noqa: BLE001 - a pending lookup must not block replies
        return None
    if user is None:
        return None
    conversations = (
        db.query(Conversation)
        .filter(Conversation.user_id == user.id, Conversation.status == "active")
        .order_by(Conversation.started_at.desc())
        .all()
    )
    for conversation in conversations:
        metadata = dict(conversation.metadata_ or {})
        question = metadata.pop("pending_question", None)
        if question:
            conversation.metadata_ = metadata
            return str(question)
    return None


def _support_offer_reply(
    db: Session, phone_number: str, message_text: str
) -> tuple[str, str | None, str] | None:
    """Handle a yes/no/new question after the "pass it to staff?" offer."""
    question = _pop_unanswered(db, phone_number)
    if reply_engine.is_affirmative(message_text):
        from app.services import support_service

        db.commit()
        support_service.open_support_ticket(
            phone_number, question or "Unanswered student question"
        )
        _set_fallback_misses(db, phone_number, 0)
        return reply_engine.SUPPORT_OFFER_CONFIRM_TEXT, "support", "support"
    if reply_engine.is_negative_reply(message_text):
        _set_fallback_misses(db, phone_number, 0)
        return (
            "Okay, no problem.\n\n" + reply_engine.FLOW_END_TEXT,
            None,
            "followup",
        )
    return None


def _database_quick_reply(
    phone_number: str, message_text: str
) -> tuple[tuple[str, str | None, str] | None, str | None] | None:
    """Return (personal_reply_or_None, last_intent) or None when the DB fails."""
    db = SessionLocal()
    try:
        student, student_created = _get_or_create_student(db, phone_number)
        if student_created:
            welcome = (reply_engine.welcome_text(), "welcome", "welcome")
            _remember_turn(
                db, phone_number, welcome, student, new_student=True,
                message_text=message_text,
            )
            db.commit()
            with _known_lock:
                _known_numbers.add(phone_number)
            return welcome, None
        last_intent = _last_intent(db, phone_number)
        pending = _pop_unanswered(db, phone_number)
        if pending and reply_engine.is_affirmative(message_text):
            from app.services import support_service

            reply = (reply_engine.SUPPORT_OFFER_CONFIRM_TEXT, "support", "support")
            _set_fallback_misses(db, phone_number, 0)
            _remember_turn(db, phone_number, reply, student, message_text=message_text)
            db.commit()
            support_service.open_support_ticket(phone_number, pending)
            with _known_lock:
                _known_numbers.add(phone_number)
            return reply, last_intent
        if last_intent == reply_engine.SUPPORT_OFFER_INTENT:
            handled = _support_offer_reply(db, phone_number, message_text)
            if handled is not None:
                _remember_turn(
                    db, phone_number, handled, student, message_text=message_text
                )
                db.commit()
                with _known_lock:
                    _known_numbers.add(phone_number)
                return handled, last_intent
        _capture_programme(student, message_text)
        reply = onboarding.step(student, message_text, db)
        if reply is None:
            reply = navigation.handle(db, phone_number, student, message_text)
        if reply is None:
            reply = _personal_reply(db, student, message_text, last_intent)
        if reply is None:
            reply = _structured_reply(db, student, message_text, last_intent)
        if reply is None:
            reply = reply_engine.select_reply(
                message_text,
                last_intent,
                student=student,
                conversation_history=_recent_history(db, phone_number),
                show_menu=_menu_allowed(db, phone_number),
            )
            if reply_engine.is_generic_fallback(reply[0]):
                _remember_unanswered(db, phone_number, message_text)
            reply = _apply_fallback_chain(db, phone_number, reply)
        _remember_turn(db, phone_number, reply, student, message_text=message_text)
        db.commit()
        with _known_lock:
            _known_numbers.add(phone_number)
        return reply, last_intent
    except Exception:  # noqa: BLE001 - still answer from the rule engine
        db.rollback()
        logger.exception(
            "Database quick reply failed for %s; using rules", mask_phone(phone_number)
        )
        return None
    finally:
        db.close()


def ensure_conversation(db: Session, phone_number: str) -> tuple[User, Conversation]:
    """Return the owning user and their active conversation, creating both.

    Used by the support handoff so a staff takeover always has somewhere to
    store the conversation, even if the student has not written before.
    """
    user, _ = _get_or_create_user(db, phone_number)
    return user, _active_conversation(db, user)


def record_user_message(
    phone_number: str, message_text: str, input_type: str = "text"
) -> bool:
    """Store an inbound message without a bot reply (staff has taken over)."""
    if not database_available():
        return False

    db = SessionLocal()
    try:
        user, conversation = ensure_conversation(db, phone_number)
        db.add(
            Message(
                conversation_id=conversation.id,
                sender="user",
                body=clean_text(message_text),
                message_type=input_type,
            )
        )
        conversation.last_message_at = datetime.now(timezone.utc)
        db.commit()
        with _known_lock:
            _known_numbers.add(phone_number)
        return True
    except Exception:  # noqa: BLE001 - persistence must not break the webhook
        db.rollback()
        logger.exception("Failed to store staff-takeover message for %s", mask_phone(phone_number))
        return False
    finally:
        db.close()


def record_exchange(
    phone_number: str,
    message_text: str,
    reply: str,
    intent_type: str | None,
    routing: str,
    input_type: str = "text",
) -> bool:
    """Persist an already-sent exchange in the background; never blocks the reply."""
    if not database_available():
        return False

    db = SessionLocal()
    try:
        _persist_exchange(
            db,
            phone_number,
            message_text,
            reply_format.format_for_routing(reply, routing),
            intent_type,
            routing,
            input_type,
        )
        db.commit()
        with _known_lock:
            _known_numbers.add(phone_number)
        return True
    except Exception:  # noqa: BLE001 - persistence must not break the chat
        db.rollback()
        logger.exception("Failed to persist exchange for %s", mask_phone(phone_number))
        return False
    finally:
        db.close()


def answer_message(phone_number: str, message_text: str, input_type: str = "text") -> dict:
    if not database_available():
        result = memory_store.ask(phone_number, message_text)
        result["reply"] = reply_format.format_for_routing(
            result.get("reply"), result.get("routing")
        )
        result["persisted"] = False
        return result

    db = SessionLocal()
    try:
        result = _answer_in_db(db, phone_number, message_text, input_type)
        db.commit()
        with _known_lock:
            _known_numbers.add(phone_number)
        return result
    except Exception:  # noqa: BLE001 - never leave the student without a reply
        db.rollback()
        logger.exception(
            "Database reply failed for %s; using in-memory store",
            mask_phone(phone_number),
        )
        result = memory_store.ask(phone_number, message_text)
        result["reply"] = reply_format.format_for_routing(
            result.get("reply"), result.get("routing")
        )
        result["persisted"] = False
        return result
    finally:
        db.close()


def _answer_in_db(
    db: Session, phone_number: str, message_text: str, input_type: str = "text"
) -> dict:
    student, student_created = _get_or_create_student(db, phone_number)
    _capture_programme(student, message_text)

    if student_created:
        reply, intent_type, routing = reply_engine.welcome_text(), "welcome", "welcome"
    else:
        last_intent = _last_intent(db, phone_number)
        reply = onboarding.step(student, message_text, db)
        if reply is None:
            reply = navigation.handle(db, phone_number, student, message_text)
        if reply is None:
            reply = _personal_reply(db, student, message_text, last_intent)
        if reply is None:
            reply = _structured_reply(db, student, message_text)
        if reply is None:
            reply = reply_engine.select_reply(
                message_text,
                last_intent,
                student=student,
                conversation_history=_recent_history(db, phone_number),
                show_menu=_menu_allowed(db, phone_number),
            )
            if reply_engine.is_generic_fallback(reply[0]):
                _remember_unanswered(db, phone_number, message_text)
            reply = _apply_fallback_chain(db, phone_number, reply)
        reply, intent_type, routing = reply

    _track_intent(phone_number, intent_type, routing)
    _remember_turn(
        db, phone_number, (reply, intent_type, routing), student, student_created,
        message_text=message_text,
    )
    return _persist_exchange(
        db,
        phone_number,
        message_text,
        reply_format.format_for_routing(reply, routing),
        intent_type,
        routing,
        input_type,
    )


def _persist_exchange(
    db: Session,
    phone_number: str,
    message_text: str,
    reply: str,
    intent_type: str | None,
    routing: str,
    input_type: str = "text",
) -> dict:
    user, user_created = _get_or_create_user(db, phone_number)
    student, student_created = _get_or_create_student(db, phone_number)
    conversation = _active_conversation(db, user)

    message_text = clean_text(message_text)
    reply = clean_text(reply)

    user_message = Message(
        conversation_id=conversation.id,
        sender="user",
        body=message_text,
        message_type=input_type,
    )
    db.add(user_message)

    log = ConversationLog(
        student_id=student.student_id,
        message_text=message_text,
        intent_type=intent_type,
    )
    db.add(log)
    db.flush()

    assessed = sentiment.score_message(message_text)
    flagged = assessed.flagged or reply_engine.is_negative(message_text)
    if flagged and not assessed.flagged:
        assessed_score = reply_engine.NEGATIVE_SCORE
        severity = reply_engine.FLAG_SEVERITY
    else:
        assessed_score = assessed.score
        severity = assessed.severity or reply_engine.FLAG_SEVERITY
    log.sentiment_score = Decimal(str(assessed_score))
    if flagged:
        db.add(
            SentimentFlag(
                log_id=log.log_id,
                severity=severity,
                resolved=False,
            )
        )

    bot_message = Message(
        conversation_id=conversation.id,
        sender="bot",
        body=reply,
        message_type="text",
        intent=intent_type,
        is_answered=True,
    )
    db.add(bot_message)

    conversation.last_message_at = datetime.now(timezone.utc)
    db.flush()

    return {
        "reply": reply,
        "intent": intent_type,
        "routing": routing,
        "persisted": True,
        "is_new_student": student_created,
        "new_user": user_created,
        "conversation_id": str(conversation.id),
        "log_id": str(log.log_id),
        "flagged": flagged,
        "sentiment_score": assessed_score,
    }


def _get_or_create_user(db: Session, phone_number: str) -> tuple[User, bool]:
    user = db.query(User).filter(User.phone == phone_number).one_or_none()
    if user is not None:
        return user, False

    user = User(phone=phone_number, full_name=f"WhatsApp {phone_number}", role="student")
    db.add(user)
    db.flush()
    return user, True


def _get_or_create_student(db: Session, phone_number: str) -> tuple[Student, bool]:
    student = db.query(Student).filter(Student.phone_number == phone_number).one_or_none()
    if student is not None:
        return student, False

    student = Student(phone_number=phone_number, full_name=f"WhatsApp {phone_number}")
    db.add(student)
    db.flush()
    return student, True


def _active_conversation(db: Session, user: User) -> Conversation:
    conversation = (
        db.query(Conversation)
        .filter(Conversation.user_id == user.id, Conversation.status == "active")
        .order_by(Conversation.started_at.desc())
        .first()
    )
    if conversation is not None:
        return conversation

    conversation = Conversation(user_id=user.id, channel="whatsapp", status="active")
    db.add(conversation)
    db.flush()
    return conversation
