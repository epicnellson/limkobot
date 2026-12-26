"""Deterministic reply selection for WhatsApp and chat messages.

Shared by the in-memory stub store and the database-backed store so both
paths answer identically. Unmatched messages fall back to grounded RAG
retrieval, then the free Groq LLM, then the static fallback.
"""

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from app.services import menu_service, router_service, structured_info, timing
from app.services.llm_service import answer as llm_answer
from app.services.rag_service import (
    FALLBACK_TEXT,
    clear_last_sources,
    last_sources,
    try_answer as rag_try_answer,
)
from app.services.reply_format import FLOW_END_TEXT, menu_block

# Routings whose text can be grounded in retrieved chunks, so files attached to
# the cited documents may follow the answer.
GROUNDED_ROUTINGS = frozenset({"rag", "followup"})


@dataclass(frozen=True)
class ReplySource:
    """One cited document with the best chunk score that surfaced it."""

    document_id: str
    score: float


@dataclass
class ReplyResult:
    """A reply plus the metadata delivery needs beyond the text."""

    text: str
    intent: str | None = None
    routing: str = "rule"
    sources: tuple[ReplySource, ...] = field(default_factory=tuple)
    menu_key: str | None = None
    timetable_slots: tuple[dict, ...] = field(default_factory=tuple)
    preferred_kind: str | None = None

    def __iter__(self):
        # Keeps unpacking ``reply, intent, routing = result`` working.
        return iter((self.text, self.intent, self.routing))


def sources_for_routing(routing: str | None) -> tuple[ReplySource, ...]:
    """Collect cited documents from the last RAG call when it produced the reply."""
    if routing not in GROUNDED_ROUTINGS:
        return ()
    best: dict[str, float] = {}
    order: list[str] = []
    for chunk in last_sources():
        document_id = getattr(chunk, "document_id", None)
        if document_id is None:
            continue
        key = str(document_id)
        try:
            score = float(getattr(chunk, "score", 0.0) or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        if key not in best:
            order.append(key)
            best[key] = score
        else:
            best[key] = max(best[key], score)
    return tuple(ReplySource(document_id=key, score=best[key]) for key in order)


_FILE_REQUEST_VERBS = r"(?:send|share|give|resend|forward|attach)"
_FILE_NOUNS = (
    r"(?:file|files|pdf|pdfs|document|documents|doc|docs|image|images|photo|"
    r"photos|picture|pictures|pic|pics|screenshot|screenshots|poster|posters|"
    r"flyer|flyers|original|attachment|attachments|jpg|jpeg|png|certificate|"
    r"prospectus|letter|timetable)"
)
_FILE_NOUNS_SPECIFIC = (
    r"(?:file|files|pdf|pdfs|image|images|photo|photos|picture|pictures|pic|"
    r"pics|screenshot|screenshots|poster|posters|flyer|flyers|original|"
    r"attachment|attachments|jpg|jpeg|png)"
)
_FILE_REQUEST_PATTERNS = (
    re.compile(
        rf"(?i)\b{_FILE_REQUEST_VERBS}\b\s+(?:me|us|it|them|that|this|those)\b"
    ),
    re.compile(
        rf"(?i)\b(?:can|could|would|will|please|kindly)\s+(?:you\s+)?"
        rf"{_FILE_REQUEST_VERBS}\b"
    ),
    re.compile(
        rf"(?i)\b(?:i|we)\s+(?:need|want|would\s+like|wanna)\s+"
        rf"(?:the|a|an|that|this)\s+(?:[\w-]+\s+){{0,3}}?{_FILE_NOUNS_SPECIFIC}\b"
    ),
    re.compile(
        rf"(?i)\b{_FILE_REQUEST_VERBS}\s+(?:the|a|an|your|my)\s+"
        rf"(?:[\w-]+\s+){{0,3}}?{_FILE_NOUNS}\b"
    ),
    re.compile(
        rf"(?i)\b(?:can|could|may)\s+i\s+(?:get|have|see)\s+"
        rf"(?:the|a|an|that|this|your)\s+(?:[\w-]+\s+){{0,3}}?{_FILE_NOUNS}\b"
    ),
)
_FILE_REQUEST_EXCLUDE_RE = re.compile(
    r"(?i)(?:\b(?:how|where|who|when|what)\b[^?.!\n]{0,40}"
    r"\b(?:send|share|submit|upload|forward|attach)\b"
    r"|\b(?:can|could|should|do|may)\s+(?:i|we)\s+(?:send|share|submit|upload|forward|attach)\b)"
)
_IMAGE_REQUEST_RE = re.compile(
    r"(?i)\b(?:image|images|photo|photos|picture|pictures|pic|pics|"
    r"screenshot|screenshots|poster|posters|flyer|flyers|jpg|jpeg|png)\b"
)
_DOCUMENT_REQUEST_RE = re.compile(
    r"(?i)\b(?:file|files|pdf|pdfs|document|documents|doc|docs|"
    r"attachment|attachments|original)\b"
)


def is_file_request(message_text: str | None) -> bool:
    """True when the sender asks the bot to send back a stored original file."""
    text = (message_text or "").strip()
    if not text or _FILE_REQUEST_EXCLUDE_RE.search(text):
        return False
    return any(pattern.search(text) for pattern in _FILE_REQUEST_PATTERNS)


def preferred_kind_for(message_text: str | None) -> str | None:
    """Which attachment kind the sender named, when they named one."""
    text = message_text or ""
    if _IMAGE_REQUEST_RE.search(text):
        return "image"
    if _DOCUMENT_REQUEST_RE.search(text):
        return "document"
    return None


def _menu_count() -> int:
    return max(menu_service.option_count(), 1)


def _support_hint() -> str:
    for index, item in enumerate(menu_service.menu_items(), start=1):
        if item.get("mode") == "support":
            return f"reply {index} for Support"
    return "reply SUPPORT"


def welcome_text() -> str:
    return (
        "Welcome to Limkokwing University! How can I help you today?\n\n"
        + menu_block()
        + "\n\nOr type your question and I will do my best to help."
    )


def clarify_text() -> str:
    return (
        f"Sorry, I didn't catch that. Reply a number from 1 to {_menu_count()} "
        "to pick a topic, or type your question (for example, \"How much are the "
        "fees?\")."
    )


def distress_text() -> str:
    return (
        "Sorry to hear that. I can help with a Limkokwing issue if you tell me "
        f"what happened. If you'd like to speak with a staff member, {_support_hint()}."
    )


_KRIO_MENU_TITLES = {
    "fees": "Fees",
    "exam_schedule": "Ɛksam shɛdul",
    "registration": "Rɛjistrɛshɔn",
    "faculty": "Fakɔlti",
    "support": "Kɔntakt ɔfis",
    "finance": "Fainans",
    "hackathon": "Kakaton",
    "field_trip": "Fil trip",
    "limnight": "Limnayt",
}


def krio_welcome_text() -> str:
    lines = [
        f"{index}. {_KRIO_MENU_TITLES.get(item.get('key'), item.get('title', ''))}"
        for index, item in enumerate(menu_service.menu_items(), start=1)
    ]
    return (
        "Kushɛ! Wɛlkɔm na Limkokwing University. Aw a go ɛp yu tide?\n\n"
        "Riplai nɔmba:\n"
        + "\n".join(lines)
        + "\n\nƆ yu kin rait yu kwɛstyɔn ɛn a go ɛp yu."
    )


def welcome_back_text() -> str:
    return (
        f"Welcome back! Reply a number from 1 to {_menu_count()} to pick a topic, "
        "or type your question."
    )


def krio_welcome_back_text() -> str:
    return f"Wɛlkɔm bak! Riplai nɔmba 1–{_menu_count()} ɔ rait yu kwɛstyɔn."


def location_fallback_text() -> str:
    return (
        "Thanks for sharing your location. I can't give turn-by-turn directions "
        f"from a pin yet. Please {_support_hint()} or type your question.\n\n"
        + FLOW_END_TEXT
    )


WELCOME_TEXT = welcome_text()

CLARIFY_TEXT = clarify_text()

ASK_ID_TEXT = (
    "I can check that for you. Please send your student ID number "
    "(for example 905004466) so I can confirm it."
)

DISTRESS_TEXT = distress_text()

UNSUPPORTED_TEXT = (
    "I can read text, voice notes, images and locations right now. Please "
    "type your question, send a voice note, or share a screenshot or image."
)

IDENTITY_TEXT = (
    "I'm LimkoBot, Limkokwing University's WhatsApp assistant. I can help with "
    "fees, admissions, programmes, exams, registration, documents, campus "
    "contacts and your class details.\n\n"
    "Ask me anything about Limkokwing.\n\n"
    + FLOW_END_TEXT
)

KRIO_WELCOME_TEXT = krio_welcome_text()

WELCOME_BACK_TEXT = welcome_back_text()

KRIO_WELCOME_BACK_TEXT = krio_welcome_back_text()

_WELCOME_MARKERS = (
    "Welcome to Limkokwing University",
    "Wɛlkɔm na Limkokwing University",
)


def _last_bot_message_was_welcome(conversation_history: str | None) -> bool:
    """True when the most recent bot turn already showed the welcome menu."""
    if not conversation_history:
        return False
    for line in reversed(conversation_history.splitlines()):
        stripped = line.strip()
        if not stripped.startswith("LimkoBot:"):
            continue
        return any(marker in stripped for marker in _WELCOME_MARKERS)
    return False


def is_full_welcome(text: str | None) -> bool:
    """True when the reply is the first-contact welcome containing the menu."""
    return (text or "").strip() in (
        welcome_text(),
        krio_welcome_text(),
        WELCOME_TEXT,
        KRIO_WELCOME_TEXT,
    )


_MENU_BLOCK_MARKER = "Reply a number:"


def shows_menu_block(text: str | None) -> bool:
    """True when a reply embeds the numbered text menu (welcome/menu request)."""
    return _MENU_BLOCK_MARKER in (text or "")


def menu_list_body(reply: str | None) -> str:
    """Intro text for the interactive list (menu block stripped)."""
    prefix = (reply or "").split(_MENU_BLOCK_MARKER, 1)[0].strip()
    return prefix or "How can I help you today?"


def _greeting_reply(
    message_text: str,
    conversation_history: str | None,
    show_menu: bool | None = None,
) -> str:
    krio = _is_krio(message_text.lower())
    if show_menu is False:
        return krio_welcome_back_text() if krio else welcome_back_text()
    if krio:
        if _last_bot_message_was_welcome(conversation_history):
            return krio_welcome_back_text()
        return krio_welcome_text()
    if _last_bot_message_was_welcome(conversation_history):
        return welcome_back_text()
    return welcome_text()


BOUNDARY_WORDS = ("hi", "hey", "aro", "arɔ")

# Only conversational intents keep a deterministic reply. Every factual topic
# (fees, admissions, programmes, exams, registration, documents) is answered
# from the uploaded knowledge base so the bot never states stale hard-coded data.
RULE_INTENTS = {
    "greeting": {
        "keywords": (
            "hi",
            "hello",
            "hey",
            "good morning",
            "good afternoon",
            "good day",
            "kushɛ",
            "kushe",
            "kushɛ kushɛ",
            "aw yu du",
            "aw di body",
            "aw yu de",
            "how yu de",
            "aw una de",
            "interested in learning more",
            "learn more about limkokwing",
            "know more about limkokwing",
        ),
        "reply": WELCOME_TEXT,
    },
    "identity": {
        "keywords": (
            "who are you",
            "what are you",
            "what can you do",
            "what do you do",
            "what is limkobot",
            "what is this bot",
            "about yourself",
            "about you",
            "your name",
            "are you a bot",
            "are you human",
        ),
        "reply": IDENTITY_TEXT,
    },
    "fees": {
        "keywords": (
            "fee",
            "tuition",
            "cost",
            "price",
            "payment",
            "kost",
            "kɔst",
            "how much",
        ),
    },
    "admissions": {
        "keywords": (
            "admission",
            "apply",
            "applying",
            "applied",
            "enrol",
            "enroll",
            "enrolled",
            "application",
            "entry",
        ),
    },
    "programmes": {
        "keywords": (
            "programme",
            "program",
            "course",
            "degree",
            "diploma",
            "faculty",
            "study",
            "studying",
        ),
    },
    "exam_schedule": {
        "keywords": ("exam", "timetable", "test schedule"),
    },
    "registration": {
        "keywords": (
            "register",
            "registering",
            "registered",
            "registration",
            "semester",
            "enrolment",
            "enrollment",
        ),
    },
    "documents": {
        "keywords": ("document", "transcript", "prospectus", "certificate", "letter"),
    },
    "support": {
        "keywords": (
            "help",
            "support",
            "contact",
            "where are you",
            "location",
            "human",
            "agent",
            "talk to someone",
            "talk to a person",
            "staff",
        ),
    },
    "thanks": {
        "keywords": ("thank", "thanks", "appreciate", "tenki", "tɛnki"),
        "reply": "You're welcome!\n\n" + FLOW_END_TEXT,
    },
    "bye": {
        "keywords": ("bye", "goodbye", "see you", "aro", "arɔ"),
        "reply": "Goodbye and good luck with your studies at Limkokwing University!",
    },
}

NEGATIVE_WORDS = (
    "bad",
    "anger",
    "complaint",
    "complaints",
    "disappointed",
    "annoyed",
    "refund",
    "refunds",
    "terrible",
)

NEGATIVE_SCORE = -0.8
FLAG_SEVERITY = "high"

MENU_TRIGGERS = (
    "menu",
    "main menu",
    "show menu",
    "back to menu",
    "start",
    "home",
    "back",
    "options",
    "help",
    "0",
)

_MENU_DIGIT = re.compile(r"^([1-9])[.)\]:]?$")
_MENU_OUT_OF_RANGE = re.compile(r"^([1-9]\d?)[.)\]:]?$")

MENU = {
    str(index): {
        "key": item["key"],
        "intent": item["intent"],
        "mode": item["mode"],
        "query": item.get("query"),
    }
    for index, item in enumerate(menu_service.default_items(), start=1)
}


SUPPORT_TEXT = (
    "Support: a staff member will follow up on this chat.\n\n"
    "You can also reach the university:\n"
    "• Phone: +23279301395 or +23299200919\n"
    "• Website: www.limkokwing.edu.sl\n\n"
    "Reply with your question and I will pass it to support."
)

# Offered when the knowledge base has no grounded answer. A "yes" turns the
# unanswered question into a support ticket instead of leaving the student stuck.
SUPPORT_OFFER_INTENT = "support_offer"
SUPPORT_OFFER_TEXT = FALLBACK_TEXT
SUPPORT_OFFER_CONFIRM_TEXT = (
    "Thanks. I've passed your question to a staff member, and they will follow "
    "up on this chat.\n\n" + FLOW_END_TEXT
)
NO_MORE_PROGRAMMES_TEXT = (
    "I couldn't find that in the university information I have. Those are all "
    "the programmes I can confirm.\n\n"
    "If you tell me the name of a programme, I can check what I have on it."
)
FALLBACK_CLARIFY_TEXT = (
    "I'm not sure I caught that. Could you tell me a bit more, or choose one "
    "of these topics?"
)
FALLBACK_SUGGESTIONS = (
    ("topic_fees", "Fees"),
    ("topic_exam_schedule", "Exam schedule"),
    ("topic_registration", "Registration"),
)
FALLBACK_SUGGESTION_QUERIES = {
    "topic_fees": "How much are the fees?",
    "topic_exam_schedule": "What is the exam schedule?",
    "topic_registration": "How do I register?",
}


def fallback_chain_reply(
    previous_misses: int,
) -> tuple[str, str | None, str]:
    """Escalate a question the bot could not answer.

    The first miss asks one clarifying question (with suggested topics); the
    second consecutive miss offers a human handoff instead of looping.
    """
    if previous_misses >= 1:
        return SUPPORT_OFFER_TEXT, None, "rag"
    return FALLBACK_CLARIFY_TEXT, "clarify", "clarify"


def suggestion_query(button_id: str | None) -> str | None:
    """Map a quick-reply button id back to a normal question."""
    return FALLBACK_SUGGESTION_QUERIES.get((button_id or "").strip())


def _rag(
    query: str, student=None, conversation_history: str | None = None
) -> str | None:
    if conversation_history:
        if student is None:
            return rag_try_answer(query, conversation_history=conversation_history)
        return rag_try_answer(
            query, student=student, conversation_history=conversation_history
        )
    if student is None:
        return rag_try_answer(query)
    return rag_try_answer(query, student=student)


def _rag_call(query: str, student=None, conversation_history: str | None = None):
    clear_last_sources()
    with timing.timed("retrieval"):
        if conversation_history:
            return _rag(query, student, conversation_history=conversation_history)
        return _rag(query, student)


def _ask_llm(text: str, conversation_history: str | None = None) -> str | None:
    with timing.timed("llm"):
        if conversation_history:
            return llm_answer(text, conversation_history=conversation_history)
        return llm_answer(text)


def _support_reply(student=None, conversation_history: str | None = None) -> str:
    """Ground contact details in the KB, then invite a human handoff."""
    grounded = _rag_call(
        "student support contact phone number, email and office location",
        student,
        conversation_history,
    )
    if grounded:
        return grounded + "\n\nA staff member will follow up on anything else."
    return SUPPORT_TEXT


LOCATION_FALLBACK_TEXT = location_fallback_text()


def location_reply(student=None, conversation_history: str | None = None) -> str:
    """Grounded campus address/contact reply for an inbound location pin."""
    grounded = _rag_call(
        "campus location, address and contact details", student, conversation_history
    )
    return grounded or location_fallback_text()


# Factual intents are answered only from the uploaded knowledge base; the bot
# never falls back to a hard-coded figure or date.
RAG_FIRST_INTENTS = frozenset(
    {"fees", "admissions", "programmes", "exam_schedule", "registration", "documents"}
)

# Intents the conversation context remembers between turns.
CONTEXT_INTENTS = RAG_FIRST_INTENTS | {SUPPORT_OFFER_INTENT}

# A menu number is not a real question, so ask RAG a proper query for that topic.
MENU_RAG_QUERIES = {
    "fees": "application form fee and tuition fees per programme",
    "exam_schedule": "examination timetable and exam dates",
    "registration": "student portal registration and semester course registration steps",
    "programmes": "full list of programmes and courses offered",
    "faculty": "departments, programmes offered, head of department and year leaders",
    "finance": "finance office fees payment methods and contact",
    "hackathon": "Limkokwing hackathon dates, venue, fees, registration and contacts",
    "field_trip": "Limkokwing field trip dates, venue, fees, registration and contacts",
    "limnight": "Limnight event dates, venue, fees, registration and contacts",
}

# Useful, stable answers for menu topics when the knowledge base has no match,
# instead of the generic "still learning" text.
MENU_FALLBACKS = {
    "registration": (
        "Registration is done in the student portal. Sign in, or activate your "
        "account if you never got a login, at "
        "https://luct-sl.vercel.app/student-login, then register your semester "
        "courses.\n\nIf the portal will not let you register, reply SUPPORT and "
        "a staff member will help."
    ),
}


def _topic_fallback(intent: str | None) -> str:
    if intent in MENU_FALLBACKS:
        return MENU_FALLBACKS[intent]
    for item in menu_service.default_items():
        if item["intent"] == intent and item.get("fallback"):
            return item["fallback"]
    return FALLBACK_TEXT


# Short follow-ups such as "yes" continue the previous topic instead of
# re-showing the main menu. Only these topic intents are worth continuing.
CONTINUE_RAG_QUERIES = {
    **MENU_RAG_QUERIES,
    "admissions": "admission requirements and how to apply",
    "documents": "how to request documents, transcripts and prospectus",
}

_AFFIRMATIVE_CORE = frozenset(
    {
        "yes",
        "yeah",
        "yep",
        "y",
        "ok",
        "okay",
        "sure",
        "please",
        "continue",
        "go",
        "send",
        "alright",
        "fine",
    }
)
_AFFIRMATIVE_FILLER = _AFFIRMATIVE_CORE | {
    "ahead",
    "it",
    "that",
    "thats",
    "and",
    "the",
    "details",
    "me",
    "for",
    "more",
    "info",
    "now",
}

_NEGATIVE_CORE = frozenset({"no", "nope", "nah", "n", "cancel", "stop", "not"})
_NEGATIVE_FILLER = _NEGATIVE_CORE | {"thanks", "thank", "you", "now", "please", "the", "info"}

_CONTINUE_PHRASES = frozenset(
    {
        "others",
        "the others",
        "others please",
        "the others please",
        "rest",
        "the rest",
        "the rest of them",
        "more",
        "more please",
    }
)


def _is_continue_phrase(text: str) -> bool:
    return " ".join(re.findall(r"[a-z]+", text)) in _CONTINUE_PHRASES


def _reply_words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower().replace("'", ""))


def _is_affirmative(text: str) -> bool:
    words = _reply_words(text)
    if not words or len(words) > 6:
        return False
    return bool(set(words) & _AFFIRMATIVE_CORE) and set(words) <= _AFFIRMATIVE_FILLER


def _is_negative_reply(text: str) -> bool:
    words = _reply_words(text)
    if not words or len(words) > 6:
        return False
    return bool(set(words) & _NEGATIVE_CORE) and set(words) <= _NEGATIVE_FILLER


_ACK_PHRASES = frozenset(
    {
        "ok",
        "okay",
        "k",
        "kk",
        "alright",
        "noted",
        "received",
        "got it",
        "cool",
        "fine",
        "thanks",
        "thank you",
        "thank u",
        "ok thanks",
        "okay thanks",
        "ok thank you",
        "okay thank you",
        "well received",
        "seen",
        "understood",
        "no problem",
        "great",
        "nice",
    }
)


def is_acknowledgement(text: str) -> bool:
    """True for short acknowledgements like "OK", "thanks" or a thumbs-up."""
    low = (text or "").strip().lower()
    if not low:
        return False
    if re.fullmatch(r"[\U0001f44d\U0001f64f\s]+", low):
        return True
    words = _reply_words(low)
    if not words or len(words) > 4:
        return False
    return " ".join(words) in _ACK_PHRASES


def is_affirmative(text: str) -> bool:
    return _is_affirmative(text)


def is_negative_reply(text: str) -> bool:
    return _is_negative_reply(text)


def is_registration_form_question(text: str) -> bool:
    """True for "what should I reply for programme?" style form questions."""
    low = (text or "").lower()
    if "programme field" in low or "program field" in low or "course field" in low:
        return True
    if not any(word in low for word in ("programme", "program", "course")):
        return False
    action = any(
        word in low
        for word in ("reply", "answer", "put", "fill", "write", "enter", "select", "choose")
    )
    place = any(
        word in low
        for word in ("for", "under", "field", "form", "option", "column", "section")
    )
    return action and place


def registration_form_reply(student=None) -> str:
    """Answer "what do I put for programme?" from the saved student profile."""
    programme = (getattr(student, "programme", None) or "").strip()
    semester = (getattr(student, "semester", None) or "").strip()
    if not programme:
        return (
            "For the programme field, use the name of the programme you are "
            "registered for (for example, BSc (Hons) Software Engineering with "
            "Multimedia). Send your student ID and I can confirm yours.\n\n"
            + FLOW_END_TEXT
        )
    lines = [f"For the programme field, reply: {programme}"]
    if semester:
        lines.append(f"Semester: {semester}")
    lines.append(
        "If the form asks for a class code, use the code on your class timetable "
        "(for example BSEM 3101)."
    )
    return "\n".join(lines) + "\n\n" + FLOW_END_TEXT


def _continue_intent(
    intent: str, student=None, conversation_history: str | None = None
) -> tuple[str, str | None, str]:
    """Answer the previous topic again, preferring the knowledge base."""
    query = CONTINUE_RAG_QUERIES.get(intent)
    if query:
        reply = _rag_call(query, student, conversation_history)
        if reply:
            return reply, intent, "followup"
    rule = RULE_INTENTS.get(intent)
    if rule and rule.get("reply"):
        return rule["reply"], intent, "followup"
    return _topic_fallback(intent), intent, "followup"


KRIO_MARKERS = {
    "aw",
    "di",
    "mi",
    "yu",
    "wetin",
    "naw",
    "una",
    "abeg",
    "tenki",
    "tɛnki",
    "kushɛ",
    "kushe",
    "bɔku",
    "smɔl",
    "padi",
    "dɔn",
    "na",
    "de",
    "gɛt",
    "sabi",
    "tɔk",
    "wã",
    "bɛtɛ",
    "yaa",
    "ɔmɔs",
    "omɔs",
    "omoh",
    "ɔmoh",
    "fɔ",
    "dɛn",
    # Speech-to-text spelling variants the Whisper models commonly emit.
    "dey",
    "dat",
    "dis",
    "gud",
    "wok",
    "bɔdi",
    "bodi",
    "mɔni",
    "mone",
    "pɔsin",
    "pesin",
    "sɔri",
    "sori",
    "plis",
    "pliz",
    "bikɔs",
    "bikos",
}


KRIO_GREETINGS = (
    "kushɛ",
    "kushe",
    "kushɛ kushɛ",
    "aw yu du",
    "aw di body",
    "how di body",
    "aw yu de",
    "how yu de",
    "aw una de",
    "tenki ya",
)


def _is_krio(text: str) -> bool:
    lowered = text.lower()
    return _looks_krio(text) or any(greeting in lowered for greeting in KRIO_GREETINGS)


def _looks_krio(text: str) -> bool:
    tokens = set(re.findall(r"[a-zɛɔã]+", text.lower()))
    return len(tokens & KRIO_MARKERS) >= 2


# Fuzzy fallback for simple typos ("helo", "fess", "registraton"). Only single
# words of at least four letters take part, and the similarity must be high, so
# ordinary conversation is not pulled into a topic by accident.
_FUZZY_MIN_KEYWORD_LEN = 4
_FUZZY_THRESHOLD = 0.82
_KEYWORD_FORMS: dict[str, tuple[str, ...]] = {}


def _fuzzy_word_match(words: list[str], keyword: str) -> bool:
    for word in words:
        if abs(len(word) - len(keyword)) > 2:
            continue
        if SequenceMatcher(None, word, keyword).ratio() >= _FUZZY_THRESHOLD:
            return True
    return False


_SHORTHAND = {
    "hw": "how",
    "wat": "what",
    "u": "you",
    "ur": "your",
    "pls": "please",
    "plz": "please",
}
_SHORTHAND_RE = re.compile(
    r"\b(?:" + "|".join(sorted(_SHORTHAND, key=len, reverse=True)) + r")\b"
)


def _normalise_for_matching(text: str) -> str:
    """Expand common SMS shorthand before keyword matching."""
    return _SHORTHAND_RE.sub(lambda match: _SHORTHAND[match.group(0)], text)


def _keyword_forms(keyword: str) -> tuple[str, ...]:
    """Return the keyword plus its common plural, for whole-word matching.

    Matching whole words only is essential: a bare substring test made
    "coffee" match "fee" and "costume" match "cost", so ordinary messages were
    routed to the fees topic.
    """
    cached = _KEYWORD_FORMS.get(keyword)
    if cached is not None:
        return cached
    forms = {keyword}
    if " " not in keyword:
        if keyword.endswith("y") and len(keyword) > 1:
            forms.add(keyword[:-1] + "ies")
        elif keyword.endswith(("s", "x", "z", "ch", "sh")):
            forms.add(keyword + "es")
        else:
            forms.add(keyword + "s")
    _KEYWORD_FORMS[keyword] = tuple(forms)
    return _KEYWORD_FORMS[keyword]


def _matches(text: str, keyword: str) -> bool:
    if keyword in BOUNDARY_WORDS:
        return re.search(rf"\b{re.escape(keyword)}\b", text) is not None
    for form in _keyword_forms(keyword):
        if re.search(rf"\b{re.escape(form)}\b", text):
            return True
    if " " not in keyword and len(keyword) >= _FUZZY_MIN_KEYWORD_LEN:
        words = re.findall(r"[a-zɛɔã]+", text)
        return _fuzzy_word_match(words, keyword)
    return False


_TYPO_MENU_TRIGGERS = frozenset({"menu", "options", "start"})


def _is_menu_typo(word: str, trigger: str) -> bool:
    """True for a small edit to a trigger, with tight guards on short words."""
    if abs(len(word) - len(trigger)) > 1:
        return False
    if len(word) == len(trigger):
        diffs = [
            index
            for index, (left, right) in enumerate(zip(word, trigger))
            if left != right
        ]
        if len(diffs) == 1:
            if trigger not in _TYPO_MENU_TRIGGERS and len(trigger) < 6:
                return False
            return word[:2] == trigger[:2]
        if len(diffs) == 2 and diffs[1] == diffs[0] + 1:
            first, second = diffs
            return (
                word[first] == trigger[second]
                and word[second] == trigger[first]
            )
        return False
    if word[0] != trigger[0]:
        return False
    shorter, longer = (word, trigger) if len(word) < len(trigger) else (trigger, word)
    i = j = 0
    skipped = False
    while i < len(shorter) and j < len(longer):
        if shorter[i] == longer[j]:
            i += 1
            j += 1
            continue
        if skipped:
            return False
        skipped = True
        j += 1
    return True


def is_menu_request(message_text: str) -> bool:
    """True for menu keywords (menu/start/home/options/help) and typos.

    ``back`` is only a menu trigger when sent alone; Part D routes it through
    the navigation stack inside an active flow.
    """
    raw = (message_text or "").lower().strip().strip(" .!?:,;")
    if not raw:
        return False
    if raw in MENU_TRIGGERS:
        return True
    words = re.findall(r"[a-z]+", raw)
    if " ".join(words) in MENU_TRIGGERS:
        return True
    if len(words) != 1:
        return False
    word = words[0]
    if len(word) < 4:
        return False
    if any(_matches(word, keyword) for keyword in RULE_INTENTS["greeting"]["keywords"]):
        return False
    for trigger in MENU_TRIGGERS:
        if " " in trigger or len(trigger) < 4:
            continue
        if _is_menu_typo(word, trigger):
            return True
    return False


def _menu_option(text: str) -> dict | None:
    """Resolve a menu number against the current (possibly DB-edited) menu."""
    cleaned = (text or "").strip()
    match = _MENU_DIGIT.match(cleaned)
    if match is None:
        return None
    items = menu_service.menu_items()
    index = int(match.group(1)) - 1
    if 0 <= index < len(items):
        return items[index]
    return None


def _configured_menu_content(item: dict | None) -> str | None:
    content = ((item or {}).get("content") or "").strip()
    if not content:
        return None
    return content + "\n\n" + FLOW_END_TEXT


def _configured_content_for_intent(intent: str | None) -> str | None:
    if not intent:
        return None
    for item in menu_service.menu_items():
        if item.get("intent") == intent:
            content = _configured_menu_content(item)
            if content:
                return content
    return None


def _menu_reply(
    item: dict, student=None, conversation_history: str | None = None
) -> tuple[str, str | None, str]:
    """Build the reply for one selected menu entry."""
    intent = item.get("intent")
    mode = item.get("mode")
    configured = _configured_menu_content(item)
    if configured:
        return configured, intent, "menu"
    if mode == "support":
        return _support_reply(student, conversation_history), intent, "menu"
    if mode == "faculty":
        from app.services import faculty_service

        return faculty_service.menu_reply(student), intent, "menu"
    if mode == "finance":
        from app.services import finance_service

        return finance_service.menu_reply(student), intent, "menu"
    content = (item.get("content") or "").strip()
    if mode == "content":
        query = item.get("query")
        reply = _rag_call(query, student, conversation_history) if query else None
        return reply or _topic_fallback(intent), intent, "menu"
    query = item.get("query") or MENU_RAG_QUERIES.get(intent or "")
    if query:
        reply = _rag_call(query, student, conversation_history) or _topic_fallback(
            intent
        )
    else:
        reply = content or _topic_fallback(intent)
    return reply, intent, "menu"


def _is_low_information(text: str) -> bool:
    """True for symbols, lone letters/digits or very short junk.

    Such messages carry no question, so calling the LLM only costs time and
    produces inconsistent wording (the model paraphrases the menu each time).
    Answer them deterministically instead.
    """
    letters = re.findall(r"[a-zɛɔã]", text.lower())
    if len(letters) < 2:
        # A student ID is mostly digits; never answer it with "didn't catch that".
        return re.fullmatch(r"\d{5,15}", text.strip()) is None
    words = re.findall(r"[a-zɛɔã]+", text.lower())
    return len(words) == 1 and len(words[0]) <= 2


def menu_intent(message_text: str) -> str | None:
    """Return the intent for a numbered menu reply, or None."""
    option = _menu_option((message_text or "").strip().lower())
    return option["intent"] if option else None


def menu_key_for(message_text: str) -> str | None:
    """Return the media owner id for a numbered menu choice, or None."""
    option = _menu_option((message_text or "").strip().lower())
    if not option or not option.get("key"):
        return None
    return f"menu_{option['key']}"


_ROUTER_RAG_INTENTS = frozenset(
    {
        "fees",
        "exam_schedule",
        "timetable",
        "registration",
        "documents",
        "limkokwing_faq",
    }
)
_ROUTER_PERSONAL_INTENTS = frozenset(
    {"my_name", "my_class", "my_programme", "my_semester"}
)


def _router_reply(
    message_text: str,
    student,
    conversation_history: str | None = None,
    show_menu: bool | None = None,
) -> tuple[str, str | None, str] | None:
    """Optional LLM router; ``None`` keeps the normal fallback path."""
    profile = (
        getattr(student, "full_name", None)
        if getattr(student, "otp_verified", False) is True
        else None
    )
    decision = router_service.classify(
        message_text,
        student_profile=profile,
        pending_intent=getattr(student, "pending_intent", None),
        conversation_history=conversation_history,
    )
    if decision is None or decision.confidence < 0.5:
        return None

    intent = decision.intent
    if decision.is_correction:
        return (
            "Got it. I won't change your record by guessing. Please send the "
            "correct student ID so I can confirm it.",
            "correction",
            "clarify",
        )
    if decision.needs_clarification and decision.clarifying_question:
        return decision.clarifying_question, intent, "clarify"
    if intent == "unclear":
        return clarify_text(), None, "clarify"
    if intent == "unsupported_message":
        return UNSUPPORTED_TEXT, intent, "rule"
    if intent == "complaint_or_distress" or decision.sentiment == "distressed":
        return distress_text(), "support", "rule"
    if intent == "support_human":
        return _support_reply(student, conversation_history), "support", "rule"
    if decision.needs_student_id or intent in _ROUTER_PERSONAL_INTENTS:
        return ASK_ID_TEXT, intent, "clarify"
    if intent in _ROUTER_RAG_INTENTS:
        query = decision.entities.topic or message_text
        reply = _rag_call(query, student, conversation_history)
        if reply:
            return reply, intent, "rag"
        return None
    if intent == "greeting":
        return (
            _greeting_reply(message_text, conversation_history, show_menu),
            "greeting",
            "rule",
        )
    return None


def select_reply(
    message_text: str,
    last_intent: str | None = None,
    student=None,
    conversation_history: str | None = None,
    show_menu: bool | None = None,
) -> tuple[str, str | None, str]:
    """Return (reply, intent_type, routing) for a message.

    Order: menu/dot-number -> menu keywords -> follow-up continuation -> Krio
    RAG/LLM -> keyword rules -> RAG -> general LLM -> static fallback.
    ``show_menu=False`` keeps the full menu out of greeting replies; the menu
    keyword still shows it. ``None`` keeps the legacy history-based greeting.
    ``last_intent`` lets a short "yes"/"no" continue the previous topic. RAG is
    used only above ``RAG_MIN_SCORE``. When ``student`` is given, fee answers
    are narrowed to that student's programme tier. ``conversation_history`` is
    the recent exchange transcript, passed to the router/RAG/LLM prompts.
    """
    text = message_text.lower().strip()
    match_text = _normalise_for_matching(text)

    menu_option = _menu_option(text)
    if menu_option:
        return _menu_reply(menu_option, student, conversation_history)

    if is_menu_request(text):
        return welcome_text(), "menu", "menu"

    if _MENU_OUT_OF_RANGE.match(text):
        count = max(menu_service.option_count(), 1)
        return (
            f"Please reply a number from 1 to {count} to choose a topic, or type "
            "your question.",
            None,
            "menu",
        )

    if is_registration_form_question(text):
        return registration_form_reply(student), "registration", "registration"

    if last_intent:
        if last_intent == SUPPORT_OFFER_INTENT:
            if _is_affirmative(text):
                return SUPPORT_OFFER_CONFIRM_TEXT, "support", "support"
            if _is_negative_reply(text):
                return (
                    "Okay, no problem.\n\n" + FLOW_END_TEXT,
                    None,
                    "followup",
                )
        if last_intent == "programmes" and structured_info.is_more_programmes_request(text):
            return NO_MORE_PROGRAMMES_TEXT, "programmes", "followup"
        if _is_continue_phrase(text):
            return _continue_intent(
                last_intent, student=student, conversation_history=conversation_history
            )
        if _is_affirmative(text):
            return _continue_intent(
                last_intent, student=student, conversation_history=conversation_history
            )
        if _is_negative_reply(text):
            return (
                "Okay, no problem.\n\n" + FLOW_END_TEXT,
                None,
                "followup",
            )

    rag_attempted = False
    llm_attempted = False
    if _looks_krio(text):
        rag_attempted = True
        rag_reply = _rag_call(message_text, student, conversation_history)
        if rag_reply:
            return rag_reply, None, "rag"
        llm_attempted = True
        generated = _ask_llm(message_text, conversation_history)
        if generated:
            return generated, None, "llm"

    matched = [
        name
        for name, rule in RULE_INTENTS.items()
        if any(_matches(match_text, keyword) for keyword in rule["keywords"])
    ]
    if matched:
        chosen = matched[0]
        # "Hi, what are the fees?" contains a greeting and a real topic. The
        # topic must win so the student is not shown the welcome menu again.
        topics = [
            name
            for name in matched
            if name in RAG_FIRST_INTENTS or name == "support"
        ]
        if chosen == "identity":
            # "are you human" also matches the support keyword "human"; the
            # identity question must win unless a real topic was asked too.
            topic = next((name for name in topics if name in RAG_FIRST_INTENTS), None)
            if topic:
                chosen = topic
        elif chosen == "greeting" and topics:
            chosen = topics[0]
        if chosen == "greeting":
            return (
                _greeting_reply(text, conversation_history, show_menu),
                chosen,
                "rule",
            )
        if chosen == "support":
            return _support_reply(student, conversation_history), chosen, "rule"
        if chosen in RAG_FIRST_INTENTS:
            configured = _configured_content_for_intent(chosen)
            if configured:
                return configured, chosen, "rule"
            return (
                _rag_call(message_text, student, conversation_history)
                or _topic_fallback(chosen),
                chosen,
                "rule",
            )
        return RULE_INTENTS[chosen].get("reply") or FALLBACK_TEXT, chosen, "rule"

    if _is_low_information(text):
        return clarify_text(), None, "clarify"

    if not rag_attempted:
        rag_reply = _rag_call(message_text, student, conversation_history)
        if rag_reply:
            return rag_reply, None, "rag"

    if not llm_attempted:
        routed = _router_reply(
            message_text,
            student,
            conversation_history,
            show_menu=show_menu,
        )
        if routed is not None:
            return routed
        generated = _ask_llm(message_text, conversation_history)
        if generated:
            return generated, None, "llm"

    return SUPPORT_OFFER_TEXT, None, "rag"


def select_reply_result(
    message_text: str,
    last_intent: str | None = None,
    student=None,
    conversation_history: str | None = None,
    show_menu: bool | None = None,
) -> ReplyResult:
    """Like :func:`select_reply` but carries citations and the chosen menu key."""
    clear_last_sources()
    text, intent, routing = select_reply(
        message_text,
        last_intent=last_intent,
        student=student,
        conversation_history=conversation_history,
        show_menu=show_menu,
    )
    return ReplyResult(
        text=text,
        intent=intent,
        routing=routing,
        sources=sources_for_routing(routing),
        menu_key=menu_key_for(message_text) if routing == "menu" else None,
    )


_NEGATIVE_RE = re.compile(r"\b(?:" + "|".join(NEGATIVE_WORDS) + r")\b")


def is_negative(message_text: str) -> bool:
    # Whole-word matching only: a substring test flagged "badge" as distress.
    return _NEGATIVE_RE.search((message_text or "").lower()) is not None


def is_generic_fallback(reply: str) -> bool:
    """True when a reply is only the static "couldn't find it" offer."""
    text = (reply or "").strip()
    for candidate in (FALLBACK_TEXT, SUPPORT_OFFER_TEXT):
        head = candidate.split("\n", 1)[0].strip()
        if head and text.startswith(head):
            return True
    return False
