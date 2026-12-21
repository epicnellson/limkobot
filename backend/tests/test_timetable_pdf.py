from io import BytesIO
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

from app.routers import webhook
from app.services import (
    chat_store,
    dedupe,
    reply_engine,
    support_service,
    timetable_lookup,
    timetable_pdf,
    whatsapp_service,
)

SLOTS = (
    {
        "programme": "BICT2101",
        "semester": "5",
        "day": "Tuesday",
        "time": "14:30-17:30",
        "course": "Software Engineering",
        "room": "Lab 2",
        "lecturer": "Mr. Bangura",
    },
    {
        "programme": "BICT2101",
        "semester": "5",
        "day": "Monday",
        "time": "8:30-11:30",
        "course": "Probability",
        "room": "Studio 4",
        "lecturer": "",
    },
)

ROWS = [
    {
        "programme": "BICT2101",
        "semester": "5",
        "day": "Tuesday",
        "time": "14:30-17:30",
        "course_name": "Software Engineering",
        "room": "Lab 2",
        "lecturer": "Mr. Bangura",
        "raw": "Lab 2 | Software Engineering | Mr. Bangura",
    },
    {
        "programme": "BICT2101",
        "semester": "5",
        "day": "Monday",
        "time": "8:30-11:30",
        "course_name": "",
        "course_code": "",
        "room": "Studio 4",
        "lecturer": "",
        "raw": "MATH30 - Probability",
    },
]


class _Query:
    def __init__(self, items):
        self._items = items

    def filter(self, *args, **kwargs):
        return self

    def limit(self, _count):
        return self

    def all(self):
        return self._items


class _Db:
    def __init__(self, rows=None):
        self._rows = rows or []

    def query(self, model, *args, **kwargs):
        if getattr(model, "__name__", "") == "TimetableSlot":
            return _Query(self._rows)
        return _Query([])


def _student(**overrides):
    values = {
        "id_number": None,
        "programme": "BICT 2101",
        "onboarding_state": "complete",
        "otp_verified": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _pdf_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_answer_remembers_normalised_slots_for_pdf_delivery():
    timetable_lookup.clear_last_slots()
    student = _student()

    reply, intent, routing = timetable_lookup.answer(_Db(rows=ROWS), student, "my timetable")

    assert (intent, routing) == ("timetable", "timetable")
    slots = timetable_lookup.last_slots()
    assert [slot["day"] for slot in slots] == ["Monday", "Tuesday"]
    assert slots[0]["course"] == "MATH30 - Probability"
    assert slots[0]["room"] == "Studio 4"
    assert slots[1]["course"] == "Software Engineering"
    assert slots[1]["lecturer"] == "Mr. Bangura"
    assert "Software Engineering" in reply

    timetable_lookup.clear_last_slots()
    assert timetable_lookup.last_slots() == []


def test_answer_without_timetable_clears_slots():
    timetable_lookup._LAST_SLOTS.items = [
        {"day": "Monday", "course": "Stale"}
    ]

    timetable_lookup.answer(
        _Db(rows=ROWS), _student(programme="UNKNOWN 9999"), "my timetable"
    )

    assert timetable_lookup.last_slots() == []


def test_build_pdf_contains_the_schedule_and_groups_by_day():
    pdf_bytes = timetable_pdf.build(SLOTS)

    assert pdf_bytes.startswith(b"%PDF")
    text = _pdf_text(pdf_bytes)
    assert "LimkoBot Timetable" in text
    assert "BICT2101" in text
    assert "Semester 5" in text
    assert "Monday" in text
    assert "Tuesday" in text
    assert "Software Engineering" in text
    assert "Lab 2" in text
    assert "Mr. Bangura" in text
    assert text.index("Monday") < text.index("Tuesday")


def test_filename_is_safe_and_identifies_the_timetable():
    assert timetable_pdf.filename(SLOTS) == "timetable_BICT2101_semester_5.pdf"
    assert timetable_pdf.filename(()) == "timetable.pdf"
    unsafe = ({"programme": "BICT/2101!", "semester": "5"},)
    assert "/" not in timetable_pdf.filename(unsafe)


def test_quick_reply_result_attaches_slots_only_for_timetable_routing(monkeypatch):
    monkeypatch.setattr(timetable_lookup, "last_slots", lambda: list(SLOTS))
    monkeypatch.setattr(
        chat_store,
        "quick_reply",
        lambda _phone, _text: ("Timetable text", "timetable", "timetable"),
    )

    result = chat_store.quick_reply_result("232760000010", "my timetable")

    assert result.routing == "timetable"
    assert result.timetable_slots == SLOTS

    monkeypatch.setattr(
        chat_store, "quick_reply", lambda _phone, _text: ("Hi", "greeting", "rule")
    )
    other = chat_store.quick_reply_result("232760000010", "hi")
    assert other.timetable_slots == ()


def _wire_webhook(monkeypatch, result, *, configured=True):
    sent: list[tuple[str, str]] = []
    uploads: list[tuple[bytes, str, str]] = []
    documents: list[tuple[str, str, str | None]] = []

    monkeypatch.setattr(support_service, "bot_is_paused", lambda _phone: False)
    monkeypatch.setattr(chat_store, "record_exchange", lambda *a, **k: None)
    monkeypatch.setattr(chat_store, "quick_reply_result", lambda _phone, _text: result)
    monkeypatch.setattr(whatsapp_service, "is_configured", lambda: configured)
    monkeypatch.setattr(
        whatsapp_service,
        "send_message",
        lambda to, text: sent.append((to, text)) or {"ok": 1},
    )

    def upload(content, mime_type="audio/mpeg", filename="reply.mp3"):
        uploads.append((content, mime_type, filename))
        return "wamid-pdf"

    def send_document(to, media_id, filename=None):
        documents.append((to, media_id, filename))
        return {"ok": 1}

    monkeypatch.setattr(whatsapp_service, "upload_media", upload)
    monkeypatch.setattr(whatsapp_service, "send_document", send_document)
    dedupe.reset_dedupe()
    return sent, uploads, documents


def test_answer_and_persist_sends_timetable_pdf_document(monkeypatch):
    text = "BICT2101 timetable\nMonday - Probability"
    result = reply_engine.ReplyResult(
        text=text,
        intent="timetable",
        routing="timetable",
        timetable_slots=SLOTS,
    )
    sent, uploads, documents = _wire_webhook(monkeypatch, result)

    reply, routing = webhook._answer_and_persist(
        "232760000011", "What is my timetable?"
    )

    assert routing == "timetable"
    assert reply == text
    assert sent == [("232760000011", text)]
    assert len(uploads) == 1
    content, mime_type, filename = uploads[0]
    assert mime_type == "application/pdf"
    assert filename == timetable_pdf.filename(SLOTS)
    assert content.startswith(b"%PDF")
    assert documents == [("232760000011", "wamid-pdf", filename)]


@pytest.mark.parametrize("failure", ["upload", "send", "build"])
def test_answer_and_persist_resends_text_timetable_when_pdf_fails(monkeypatch, failure):
    text = "BICT2101 timetable\nMonday - Probability"
    result = reply_engine.ReplyResult(
        text=text,
        intent="timetable",
        routing="timetable",
        timetable_slots=SLOTS,
    )
    sent, uploads, documents = _wire_webhook(monkeypatch, result)
    if failure == "upload":
        def fail_upload(content, mime_type="", filename=""):
            uploads.append((content, mime_type, filename))
            return None

        monkeypatch.setattr(whatsapp_service, "upload_media", fail_upload)
    elif failure == "send":
        monkeypatch.setattr(
            whatsapp_service,
            "send_document",
            lambda to, media_id, filename=None: None,
        )
    else:
        def explode(_slots):
            raise RuntimeError("pdf failed")

        monkeypatch.setattr(timetable_pdf, "build", explode)

    reply, routing = webhook._answer_and_persist(
        "232760000012", "What is my timetable?"
    )

    assert routing == "timetable"
    assert reply == text
    assert len(sent) == 2
    assert sent[0] == ("232760000012", text)
    resent = sent[1][1]
    assert text in resent
    assert "could not generate" in resent.lower()
    assert "don't have that detail" not in resent.lower()
    if failure == "send":
        assert len(uploads) == 1
        assert documents == []
    elif failure == "upload":
        assert len(uploads) == 1
        assert documents == []


def test_answer_and_persist_skips_pdf_without_slots_or_when_unconfigured(monkeypatch):
    text = "BICT2101 timetable\nNo classes listed."
    empty = reply_engine.ReplyResult(
        text=text, intent="timetable", routing="timetable", timetable_slots=()
    )
    sent, uploads, documents = _wire_webhook(monkeypatch, empty)

    webhook._answer_and_persist("232760000013", "What is my timetable?")
    assert uploads == []
    assert documents == []
    assert len(sent) == 1

    result = reply_engine.ReplyResult(
        text=text, intent="timetable", routing="timetable", timetable_slots=SLOTS
    )
    sent, uploads, documents = _wire_webhook(monkeypatch, result, configured=False)
    webhook._answer_and_persist("232760000014", "What is my timetable?")
    assert uploads == []
    assert documents == []
    assert sent == [("232760000014", text)]
