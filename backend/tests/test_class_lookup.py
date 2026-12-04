from types import SimpleNamespace

from app.services import class_lookup, onboarding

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


class _Db:
    def __init__(self, docs):
        self._docs = docs

    def query(self, *args, **kwargs):
        return _Query(self._docs)


def _doc(content=SAMPLE, title="BICT-SEM-1 UPDATED LIST"):
    return SimpleNamespace(content=content, title=title)


def _student(**overrides):
    values = {"id_number": None, "programme": None, "onboarding_state": "skipped"}
    values.update(overrides)
    return SimpleNamespace(**values)


def test_detects_personal_class_questions():
    assert class_lookup.is_class_question("What class am I in?")
    assert class_lookup.is_class_question("which semester am i")
    assert class_lookup.is_class_question("Can you tell me my exam schedule")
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
    assert "Source: BICT-SEM-1 UPDATED LIST" in reply
    assert intent == "class_lookup"
    assert student.programme.startswith("Bachelor of Science")


def test_answer_explains_when_id_is_missing_from_lists():
    student = _student(id_number="905004466")

    reply, _, _ = class_lookup.answer(_Db([]), student)

    assert "could not find student ID 905004466" in reply
