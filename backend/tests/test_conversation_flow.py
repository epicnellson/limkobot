"""End-to-end WhatsApp conversation flows.

These replay the exact webhook answer path (``_answer_and_persist`` ->
``chat_store.quick_reply`` -> onboarding / class lookup) against a small
in-memory stand-in for the SQLAlchemy session. They guard the field-test
regressions: a saved ID must resolve against the uploaded roster, the pending
question must be answered, the profile must be remembered, and odd messages
must never leak a tuple or get stored as a name.
"""

from types import SimpleNamespace

import pytest

from app.models import Document, Student
from app.routers import webhook
from app.services import (
    chat_store,
    onboarding,
    reply_engine,
    support_service,
    whatsapp_service,
)

PHONE = "232760000001"
ROSTER = (
    "Semester(s): 2\n"
    "Programme(s): Business Management\n"
    "CLASS: BSEM 3101\n"
    "\n"
    "905004365  Moses Bangura  Male\n"
)
EXAM_SCHEDULE = (
    "EXAMINATION TIMETABLE 2025/2026\n"
    "\n"
    "PROGRAMME: Business Management\n"
    "SEMESTER 2\n"
    "DATE: 20 October 2026  MODULE CODE: BSEM2201  TITLE: Business Law  "
    "TIME: 09:00  VENUE: Hall A\n"
)


class _Query:
    def __init__(self, session, model, column=None):
        self.session = session
        self.model = model
        self.column = column
        self._exprs = []
        self._limit = None

    def filter(self, *exprs):
        self._exprs.extend(exprs)
        return self

    def limit(self, count):
        self._limit = count
        return self

    def order_by(self, *_args):
        return self

    def join(self, *_args):
        return self

    def _rows(self):
        rows = list(self.session.tables.get(self.model, []))
        for expr in self._exprs:
            rows = [row for row in rows if _matches(row, expr)]
        if self.column is not None:
            rows = [getattr(row, self.column, None) for row in rows]
        if self._limit is not None:
            rows = rows[: self._limit]
        return rows

    def all(self):
        return self._rows()

    def first(self):
        rows = self._rows()
        return rows[0] if rows else None

    def one_or_none(self):
        rows = self._rows()
        assert len(rows) <= 1, f"multiple {self.model} rows"
        return rows[0] if rows else None

    def delete(self, **_kwargs):
        return 0


def _matches(row, expr):
    clauses = getattr(expr, "clauses", None)
    if clauses is not None:
        operator = getattr(expr.operator, "__name__", "")
        if operator == "or_":
            return any(_matches(row, clause) for clause in clauses)
        return all(_matches(row, clause) for clause in clauses)
    key = getattr(expr.left, "key", None)
    value = getattr(expr.right, "value", expr.right)
    actual = getattr(row, key, None)
    operator = getattr(expr.operator, "__name__", "")
    if "like" in operator:
        return str(value).strip("%") in (actual or "")
    return actual == value


class _FakeSession:
    def __init__(self, tables):
        self.tables = tables
        self._next_id = 100

    def query(self, model):
        column = None
        if not isinstance(model, type):
            column = model.key
            model = model.class_
        return _Query(self, model, column)

    def add(self, obj):
        self.tables.setdefault(type(obj), []).append(obj)

    def flush(self):
        for rows in self.tables.values():
            for row in rows:
                if hasattr(row, "student_id") and getattr(row, "student_id") is None:
                    self._next_id += 1
                    row.student_id = self._next_id
                if hasattr(row, "id") and getattr(row, "id") is None:
                    self._next_id += 1
                    row.id = self._next_id

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass

    def refresh(self, _obj):
        pass


def _new_student(phone):
    student = Student(phone_number=phone, full_name=f"WhatsApp {phone}")
    student.registered_phone = phone
    student.student_id = 1
    return student


@pytest.fixture
def flow(monkeypatch):
    chat_store._known_numbers.clear()
    chat_store._last_intents.clear()
    student = _new_student(PHONE)
    document = Document(
        title="BSEM class list", category="Academics", content=ROSTER
    )
    session = _FakeSession({Student: [student], Document: [document]})

    monkeypatch.setattr(chat_store, "SessionLocal", lambda: session)
    monkeypatch.setattr(chat_store, "_last_intent", lambda _db, _phone: None)
    monkeypatch.setattr(chat_store, "record_exchange", lambda *a, **k: True)
    monkeypatch.setattr(support_service, "bot_is_paused", lambda _phone: False)
    monkeypatch.setattr(reply_engine, "rag_try_answer", lambda _query: None)
    sent = []
    monkeypatch.setattr(
        whatsapp_service,
        "send_message",
        lambda to_number, text: sent.append((to_number, text)),
    )

    def add_student(phone):
        extra = _new_student(phone)
        session.tables[Student].append(extra)
        return extra

    return SimpleNamespace(
        session=session, student=student, sent=sent, add_student=add_student
    )


def _send(phone, text):
    result = webhook._answer_and_persist(phone, text)
    assert result is not None
    reply, routing = result
    assert isinstance(reply, str)
    return reply, routing


def test_id_resolves_roster_and_answers_the_pending_class_question(flow):
    reply, _ = _send(PHONE, "What class am I in?")

    assert "need your student id" in reply.lower()
    assert flow.student.onboarding_state == onboarding.ID_ONLY

    reply, _ = _send(PHONE, "905004365")

    assert "You are in BSEM 3101." in reply
    assert flow.student.pending_intent is None
    assert flow.student.full_name == "Moses Bangura"
    assert flow.student.programme == "Business Management"


def test_timetable_question_answers_after_id_with_the_full_schedule(flow):
    reply, _ = _send(PHONE, "What is my timetable?")

    assert "need your student id" in reply.lower()

    reply, routing = _send(PHONE, "905004365")

    assert routing == "timetable"
    assert "BSEM3101" in reply


def test_exam_schedule_menu_answers_after_id_is_verified(flow):
    flow.session.tables[Document].append(
        Document(
            title="Exam timetable 2025/2026",
            category="Exams",
            content=EXAM_SCHEDULE,
        )
    )

    reply, _ = _send(PHONE, "2")

    assert "which programme" in reply.lower()
    assert flow.student.pending_intent == "exam_schedule"

    reply, routing = _send(PHONE, "905004365")

    assert routing == "exam"
    assert "Thanks Moses Bangura! I verified your student ID 905004365." in reply
    assert "BSEM2201" in reply
    assert flow.student.pending_intent is None


def test_saved_id_is_reused_without_asking_again_for_class(flow):
    _send(PHONE, "What class am I in?")
    _send(PHONE, "905004365")

    reply, _ = _send(PHONE, "what class am i in?")

    assert "You are in BSEM 3101." in reply
    assert "student ID" not in reply.lower()


def test_name_question_after_id_returns_the_roster_name(flow):
    _send(PHONE, "What class am I in?")
    _send(PHONE, "905004365")

    reply, _ = _send(PHONE, "What is my name?")

    assert reply.startswith("Your name is Moses.")


def test_class_question_is_not_saved_as_a_name(flow):
    student = flow.add_student("232760000002")

    reply, _ = _send(student.phone_number, "What class am I in?")

    assert "need your student id" in reply.lower()
    assert student.full_name == "WhatsApp 232760000002"


def test_messy_id_is_extracted_instead_of_reprompting(flow):
    student = flow.add_student("232760000003")
    _send(student.phone_number, "What class am I in?")

    reply, _ = _send(student.phone_number, "My id is 90500)))))")

    assert student.id_number == "90500"
    assert "could not find student ID 90500" in reply
    assert "need your student id" not in reply.lower()


def test_semester_self_correction_is_stored(flow):
    _send(PHONE, "What class am I in?")
    _send(PHONE, "905004365")

    reply, _ = _send(PHONE, "No I am in semester 2 Dffft")

    assert "Semester 2" in reply
    assert flow.student.semester == "2"


@pytest.mark.parametrize(
    "message",
    ["What is a boy", "A", "@", "6", "Ar nor fyn", "What class are tgere 665("],
)
def test_odd_messages_never_leak_objects_or_become_names(flow, message):
    student = flow.add_student("232760000004")

    reply, _ = _send(student.phone_number, message)

    assert reply.strip()
    assert not reply.startswith("(")
    assert "', '" not in reply
    assert student.full_name == "WhatsApp 232760000004"


def test_unknown_id_timetable_falls_back_to_programme_and_semester(flow):
    reply, _ = _send(PHONE, "What is my time table?")

    assert "need your student id" in reply.lower()

    reply, _ = _send(PHONE, "905004999")

    assert "could not find" in reply.lower()
    assert "programme" in reply.lower()
    assert "didn't catch" not in reply.lower()

    reply, routing = _send(PHONE, "BSEM 3101, Semester 7")

    assert routing == "timetable"
    assert "BSEM3101" in reply
