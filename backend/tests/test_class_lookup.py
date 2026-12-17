from types import SimpleNamespace

import pytest

from app.models import User
from app.services import class_lookup, memory_store, onboarding


@pytest.fixture(autouse=True)
def _reset_memory_store():
    memory_store.reset()
    yield
    memory_store.reset()


SAMPLE = """[Auto-detected metadata]
Semester(s): 1
Programme(s): Bachelor of Science (Hons) in Information & Communication Technology
[/Auto-detected metadata]

DATE: MODULE CODE: TITLE OF EXAMINATION:
CLASS:  BICT 1101F/ Semester 1 NO. OF CANDIDATES PRESENT:
Bachelor of Science (Hons) in Information & Communication Technology
ATTENDANCE LIST
NO. ID NUMBER FULL NAME GENDER CODE DATE SIGNATURE
1 905006297 Alhassan Musa Kamara Male REG-914445
2 905004466 Mary Rashidatu Maiteh Mahoi Female REG-912516
"""


class _Query:
    def __init__(self, docs):
        self._docs = docs

    def filter(self, *args, **kwargs):
        return self

    def limit(self, _count):
        return self

    def all(self):
        return self._docs

    def one_or_none(self):
        return self._docs[0] if self._docs else None


class _Db:
    def __init__(self, docs, users=None):
        self._docs = docs
        self._users = users or []

    def query(self, model=None, *args, **kwargs):
        if model is User:
            return _Query(self._users)
        return _Query(self._docs)


def _doc(content=SAMPLE, title="BICT-SEM-1 UPDATED LIST"):
    return SimpleNamespace(content=content, title=title)


def _student(**overrides):
    values = {
        "id_number": None,
        "programme": None,
        "onboarding_state": "skipped",
        "phone_number": "23225000000",
        "registered_phone": "23225000000",
        "wa_id": None,
        "otp_verified": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_detects_personal_class_questions():
    assert class_lookup.is_class_question("What class am I in?")
    assert class_lookup.is_class_question("which semester am i")
    assert class_lookup.is_class_question("Can you tell me my exam schedule")
    assert class_lookup.is_class_question("mi class")
    assert class_lookup.is_class_question("wetin na mi semester")
    assert not class_lookup.is_class_question("How much are the fees?")


def test_extract_reads_class_programme_semester_and_name():
    info = class_lookup._extract(SAMPLE, "905004466")

    assert info is not None
    assert info["class_name"] == "BICT 1101F/ Semester 1"
    assert info["semester"] == "1"
    assert info["programme"].startswith("Bachelor of Science")
    assert info["name"] == "Mary Rashidatu Maiteh Mahoi"


def test_extract_returns_none_for_unknown_id():
    assert class_lookup._extract(SAMPLE, "111111111") is None


def test_answer_without_saved_id_asks_for_it_and_waits_for_the_reply():
    student = _student()

    reply, intent, routing = class_lookup.answer(_Db([]), student)

    assert reply == onboarding.NEED_ID
    assert intent == "class_lookup"
    assert routing == "class"
    assert student.onboarding_state == onboarding.ID_ONLY

    saved, got_intent, _ = onboarding.step(student, "905004466")

    assert student.id_number == "905004466"
    assert student.onboarding_state == onboarding.COMPLETE
    assert got_intent == "onboarding"
    assert "905004466" in saved


def test_answer_reports_the_matching_class_and_saves_programme():
    student = _student(id_number="905004466")

    reply, intent, _ = class_lookup.answer(_Db([_doc()]), student)

    assert "BICT 1101F/ Semester 1" in reply
    assert "Semester: 1" in reply
    assert "Source:" not in reply
    assert intent == "class_lookup"
    assert student.programme.startswith("Bachelor of Science")


def test_answer_explains_when_id_is_missing_from_lists():
    student = _student(id_number="905004466")

    reply, _, _ = class_lookup.answer(_Db([]), student)

    assert "could not find student ID 905004466" in reply


def test_resolve_identity_fills_name_and_programme_from_the_roster():
    student = _student(id_number="905004466")
    student.full_name = "WhatsApp 23225000000"

    info = class_lookup.resolve_identity(_Db([_doc()]), student)

    assert info is not None
    assert student.full_name == "Mary Rashidatu Maiteh Mahoi"
    assert student.programme.startswith("Bachelor of Science")


def test_resolve_identity_does_not_overwrite_a_real_name():
    student = _student(id_number="905004466")
    student.full_name = "Mary Mahoi"

    class_lookup.resolve_identity(_Db([_doc()]), student)

    assert student.full_name == "Mary Mahoi"


def test_roster_match_does_not_verify_an_unverified_student():
    student = _student(id_number="905004466", otp_verified=False)
    user = SimpleNamespace(phone="23225000000", is_verified=False)

    class_lookup.resolve_identity(_Db([_doc()], [user]), student)

    assert student.full_name == "Mary Rashidatu Maiteh Mahoi"
    assert student.otp_verified is False
    assert user.is_verified is False


def test_unverified_id_asks_for_verification_instead_of_answering():
    student = _student(id_number="905004466", otp_verified=False)

    reply, intent, _ = class_lookup.answer(_Db([_doc()]), student)

    assert reply == onboarding.NEED_ID
    assert intent == "class_lookup"
    assert student.onboarding_state == onboarding.ID_ONLY


def test_unmatched_id_does_not_verify_the_student():
    student = _student(id_number="111111111", otp_verified=False)
    user = SimpleNamespace(phone="23225000000", is_verified=False)

    assert class_lookup.resolve_identity(_Db([_doc()], [user]), student) is None
    assert student.otp_verified is False
    assert user.is_verified is False


def test_saved_id_resumes_the_pending_class_question():
    student = _student(onboarding_state=onboarding.ID_ONLY)
    student.full_name = "WhatsApp 23225000000"
    student.pending_intent = "class_lookup"

    reply, _, _ = onboarding.step(student, "905004466))", _Db([_doc()]))

    assert student.id_number == "905004466"
    assert student.full_name == "Mary Rashidatu Maiteh Mahoi"
    assert "BICT 1101F/ Semester 1" in reply
    assert student.pending_intent is None


def test_asking_for_class_without_an_id_sets_a_pending_intent():
    student = _student()

    class_lookup.answer(_Db([]), student)

    assert student.pending_intent == "class_lookup"


GARBAGE_HEADER = """[Auto-detected metadata]
Semester(s): 2
Programme(s): Bachelor of Science in Environmental Management
[/Auto-detected metadata]

CLASS:  BSEM 3101/ NO. OF CANDIDATES PRESENT:
Bachelor of Science in Environmental Management
ATTENDANCE LIST
1 905007000 John Bangura Male REG-700001
"""


def test_semester_is_not_read_from_inside_a_class_code():
    info = class_lookup._extract(GARBAGE_HEADER, "905007000")

    assert info is not None
    assert info["class_name"] == "BSEM 3101"
    assert info["semester"] == "2"


def test_ambiguous_header_semester_is_not_guessed():
    assert class_lookup._header_semester("Semester(s): 31\n") is None
    assert class_lookup._header_semester("Semester(s): 13\n") is None
    assert class_lookup._header_semester("Semester(s): 2\n") == "2"


def test_answer_omits_semester_when_the_header_is_ambiguous():
    content = (
        "[Auto-detected metadata]\n"
        "Semester(s): 31\n"
        "Programme(s): Business Management\n"
        "[/Auto-detected metadata]\n\n"
        "CLASS:  BSEM 3101/ NO. OF CANDIDATES PRESENT:\n"
        "Business Management\n"
        "ATTENDANCE LIST\n"
        "1 905007001 John Bangura Male REG-700002\n"
    )
    student = _student(id_number="905007001")

    reply, _intent, _routing = class_lookup.answer(_Db([_doc(content)]), student)

    assert "You are in BSEM 3101." in reply
    assert "Programme: Business Management" in reply
    assert "Semester:" not in reply
    assert getattr(student, "semester", None) is None


def test_semester_self_correction_is_noticed_and_saved():
    student = _student(id_number="905004466")

    reply, intent, routing = class_lookup.apply_correction(
        _Db([]), student, "No I am in semester 2"
    )

    assert reply is not None
    assert "Semester 2" in reply
    assert intent == "class_lookup"
    assert routing == "class"
    assert student.semester == "2"


def test_bare_i_am_in_semester_is_a_correction():
    student = _student(id_number="905004466")

    result = class_lookup.apply_correction(_Db([]), student, "i am in semester 3")

    assert result is not None
    assert student.semester == "3"


def test_a_question_about_semester_is_not_a_correction():
    student = _student(id_number="905004466")

    assert class_lookup.apply_correction(
        _Db([]), student, "what semester am i"
    ) is None
    assert class_lookup.apply_correction(
        _Db([]), student, "which semester am i in?"
    ) is None


def test_ensure_identity_backfills_an_older_saved_id():
    student = _student(id_number="905004466")
    student.full_name = "WhatsApp 23225000000"

    info = class_lookup.ensure_identity(_Db([_doc()]), student)

    assert info is not None
    assert student.full_name == "Mary Rashidatu Maiteh Mahoi"
    assert student.programme.startswith("Bachelor of Science")
    assert student.semester == "1"


def test_ensure_identity_skips_a_complete_profile():
    student = _student(id_number="905004466", programme="BICT")
    student.full_name = "Mary Mahoi"

    assert class_lookup.ensure_identity(_Db([_doc()]), student) is None
    assert student.full_name == "Mary Mahoi"
