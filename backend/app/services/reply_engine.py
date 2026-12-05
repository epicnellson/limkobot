"""Deterministic reply selection for WhatsApp and chat messages.

Shared by the in-memory stub store and the database-backed store so both
paths answer identically. Unmatched messages fall back to grounded RAG
retrieval, then the free Groq LLM, then the static fallback.
"""

import re

from app.services.llm_service import answer as llm_answer
from app.services.rag_service import FALLBACK_TEXT, try_answer as rag_try_answer

WELCOME_TEXT = (
    "Welcome to Limkokwing University! How can I help you today?\n\n"
    "Reply a number:\n"
    "1. Fees\n"
    "2. Exam schedule\n"
    "3. Registration\n"
    "4. Programmes\n"
    "5. Talk to support\n\n"
    "Or type your question and I will do my best to help."
)

MENU_HINT = "Reply 1. Fees, 2. Exam schedule, 3. Registration, 4. Programmes, 5. Support."

KRIO_WELCOME_TEXT = (
    "Kushɛ! Wɛlkɔm na Limkokwing University. Aw a go ɛp yu tide?\n\n"
    "Riplai nɔmba:\n"
    "1. Fees\n"
    "2. Ɛksam shɛdul\n"
    "3. Rɛjistrɛshɔn\n"
    "4. Prɔgram dɛm\n"
    "5. Kɔntakt ɔfis\n\n"
    "Ɔ yu kin rait yu kwɛstyɔn ɛn a go ɛp yu."
)

BOUNDARY_WORDS = ("hi", "hey", "aro", "arɔ")

FEES_TEXT = (
    "Fees (2026): application form NLE 250; result verification NLE 50. "
    "Degree tuition NLE 11,520 per semester (NLE 23,040 per year); diploma "
    "tuition NLE 9,600 per semester (NLE 19,200 per year). Reply with your "
    "programme for the exact schedule."
)

PROGRAMMES_TEXT = (
    "We offer 24 programmes. Undergraduate and certificate: BA (Hons) "
    "Broadcasting and Journalism; BA (Hons) Professional Communication; "
    "BA (Hons) Interior Architecture; BA (Hons) Tourism Management; "
    "Bachelor of Business (Hons) in Accounting and Finance, Business "
    "Administration, Entrepreneurship and International Business; Bachelor of "
    "Communication (Hons) in Digital Media; Bachelor of Design (Hons) in "
    "Professional Design (Visual Communication); BSc (Hons) Business "
    "Information Technology, Information and Communication Technology, "
    "Information Technology and Software Engineering with Multimedia; "
    "Certificate in Information Technology. Diploma programmes: Architectural "
    "Technology; Business Administration; Digital Photography; Graphic Design "
    "Technology; Information Technology; Interior Design; International "
    "Business; Multimedia, Advertising and Broadcasting; Sound and Music "
    "Technology. Reply with a programme for its fee and entry requirements."
)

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
            "aw yu du",
            "aw di body",
            "how yu de",
            "interested in learning more",
            "learn more about limkokwing",
            "know more about limkokwing",
        ),
        "reply": WELCOME_TEXT,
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
        "reply": FEES_TEXT,
    },
    "admissions": {
        "keywords": ("admission", "apply", "enrol", "enroll", "application", "entry"),
        "reply": (
            "To apply, visit https://luct-sl.vercel.app/apply or reply ADMISSIONS "
            "and I will send the entry requirements."
        ),
    },
    "programmes": {
        "keywords": ("programme", "program", "course", "degree", "diploma", "faculty", "study"),
        "reply": PROGRAMMES_TEXT,
    },
    "exam_schedule": {
        "keywords": ("exam", "timetable", "test schedule"),
        "reply": (
            "Exam schedule: 2026 final exams run 8-19 June. Reply with your programme "
            "and I will narrow down the paper timetable."
        ),
    },
    "registration": {
        "keywords": ("register", "registration", "semester", "enrolment", "enrollment"),
        "reply": (
            "Registration is done online through the student portal before semester start. "
            "Reply REGISTRATION for the step-by-step guide."
        ),
    },
    "documents": {
        "keywords": ("document", "transcript", "prospectus", "certificate", "letter"),
        "reply": (
            "To request a document (transcript, admission letter, prospectus), reply with "
            "the exact document name and your student or application number."
        ),
    },
    "support": {
        "keywords": ("help", "support", "contact", "where are you", "location", "human"),
        "reply": (
            "I can help with fees, exams, registration and programmes. "
            "For anything else, reply SUPPORT and a staff member will follow up."
        ),
    },
    "thanks": {
        "keywords": ("thank", "thanks", "appreciate", "tenki", "tɛnki"),
        "reply": "You're welcome! Is there anything else I can help you with? " + MENU_HINT,
    },
    "bye": {
        "keywords": ("bye", "goodbye", "see you", "aro", "arɔ"),
        "reply": "Goodbye and good luck with your studies at Limkokwing University!",
    },
}

NEGATIVE_WORDS = ("bad", "anger", "complaint", "disappointed", "annoyed", "refund", "terrible")

NEGATIVE_SCORE = -0.8
FLAG_SEVERITY = "high"

MENU_TRIGGERS = ("menu", "start", "main menu", "options", "0")

_MENU_DIGIT = re.compile(r"^([0-5])[.)\]:]$")

MENU = {
    "1": {
        "intent": "fees",
        "reply": FEES_TEXT,
    },
    "2": {
        "intent": "exam_schedule",
        "reply": (
            "Exam schedule: 2026 final exams run 8-19 June. "
            "Check faculty notice boards or reply with your programme for the paper timetable."
        ),
    },
    "3": {
        "intent": "registration",
        "reply": (
            "Registration: returning students register online through the student portal "
            "before semester start. Reply REGISTRATION for a step-by-step guide."
        ),
    },
    "4": {
        "intent": "programmes",
        "reply": PROGRAMMES_TEXT,
    },
    "5": {
        "intent": "help",
        "reply": (
            "Support: a staff member will follow up on your question. Meanwhile, "
            "you can reply 1. Fees, 2. Exam schedule, 3. Registration, 4. Programmes."
        ),
    },
}


# Informational intents answer from the uploaded knowledge base first and only
# fall back to the canned text when retrieval has no confident hit. Conversational
# intents (greeting, thanks, bye, support) stay deterministic.
RAG_FIRST_INTENTS = frozenset(
    {"fees", "admissions", "programmes", "exam_schedule", "registration", "documents"}
)

# A menu number is not a real question, so ask RAG a proper query for that topic.
MENU_RAG_QUERIES = {
    "fees": "application form fee and tuition fees per programme",
    "exam_schedule": "exam schedule and timetable",
    "registration": "registration through the student portal",
    "programmes": "full list of programmes and courses offered",
}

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


def _continue_intent(intent: str) -> tuple[str, str | None, str]:
    """Answer the previous topic again, preferring the knowledge base."""
    query = CONTINUE_RAG_QUERIES.get(intent)
    if query:
        reply = rag_try_answer(query)
        if reply:
            return reply, intent, "followup"
    rule = RULE_INTENTS.get(intent)
    if rule:
        return rule["reply"], intent, "followup"
    return FALLBACK_TEXT, None, "followup"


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
}


KRIO_GREETINGS = ("kushɛ", "kushe", "aw yu du", "aw di body", "how yu de")


def _is_krio(text: str) -> bool:
    return _looks_krio(text) or any(greeting in text for greeting in KRIO_GREETINGS)


def _looks_krio(text: str) -> bool:
    tokens = set(re.findall(r"[a-zɛɔ]+", text))
    return len(tokens & KRIO_MARKERS) >= 2


def _matches(text: str, keyword: str) -> bool:
    if keyword in BOUNDARY_WORDS:
        return re.search(rf"\b{re.escape(keyword)}\b", text) is not None
    return keyword in text


def _menu_option(text: str) -> dict | None:
    """Resolve ``1``, ``1.``, ``1)`` and similar dot-number menu forms."""
    option = MENU.get(text)
    if option is not None:
        return option
    match = _MENU_DIGIT.match(text)
    if match is not None:
        return MENU.get(match.group(1))
    return None


def select_reply(
    message_text: str, last_intent: str | None = None
) -> tuple[str, str | None, str]:
    """Return (reply, intent_type, routing) for a message.

    Order: menu/dot-number -> follow-up continuation -> Krio RAG/LLM -> keyword
    rules -> RAG -> general LLM -> static fallback. ``last_intent`` lets a short
    "yes"/"no" continue the previous topic instead of re-showing the menu. RAG
    is used only above ``RAG_MIN_SCORE``.
    """
    text = message_text.lower().strip()

    menu_option = _menu_option(text)
    if menu_option:
        intent = menu_option["intent"]
        reply = menu_option["reply"]
        rag_query = MENU_RAG_QUERIES.get(intent)
        if rag_query:
            reply = rag_try_answer(rag_query) or reply
        return reply, intent, "menu"

    if text in MENU_TRIGGERS:
        return WELCOME_TEXT, "menu", "menu"

    if last_intent:
        if _is_affirmative(text):
            return _continue_intent(last_intent)
        if _is_negative_reply(text):
            return (
                "Okay, no problem. Reply MENU whenever you need anything else.",
                None,
                "followup",
            )

    if _looks_krio(text):
        rag_reply = rag_try_answer(message_text)
        if rag_reply:
            return rag_reply, None, "rag"
        generated = llm_answer(message_text)
        if generated:
            return generated, None, "llm"

    for name, rule in RULE_INTENTS.items():
        if any(_matches(text, keyword) for keyword in rule["keywords"]):
            if name == "greeting" and _is_krio(text):
                return KRIO_WELCOME_TEXT, name, "rule"
            if name in RAG_FIRST_INTENTS:
                return rag_try_answer(message_text) or rule["reply"], name, "rule"
            return rule["reply"], name, "rule"

    rag_reply = rag_try_answer(message_text)
    if rag_reply:
        return rag_reply, None, "rag"

    generated = llm_answer(message_text)
    if generated:
        return generated, None, "llm"

    return FALLBACK_TEXT, None, "rag"


def is_negative(message_text: str) -> bool:
    text = message_text.lower()
    return any(word in text for word in NEGATIVE_WORDS)
