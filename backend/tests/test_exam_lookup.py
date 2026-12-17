from types import SimpleNamespace

from app.services import exam_lookup, reply_format

PROGRAMME = (
    "Bachelor of Science (Hons) in Information & Communication Technology"
)
DIPLOMA = "Diploma in Business Administration"

SCHEDULE = f"""EXAMINATION TIMETABLE 2025/2026

PROGRAMME: {PROGRAMME}
SEMESTER 1
DATE: 12 May 2026  MODULE CODE: CRP1101  TITLE: Programming  TIME: 09:00  VENUE: Hall A
DATE: 14 May 2026  MODULE CODE: CRP1102  TITLE: Databases  TIME: 09:00  VENUE: Hall B

PROGRAMME: {DIPLOMA}
SEMESTER 1
DATE: 13 May 2026  MODULE CODE: BUS1101  TITLE: Business Law  TIME: 11:00  VENUE: Hall C
"""

SEMESTER_SCHEDULE = f"""EXAMINATION TIMETABLE

PROGRAMME: {PROGRAMME}
SEMESTER 1
DATE: 12 May 2026  MODULE CODE: CRP1101  TITLE: Programming

PROGRAMME: {PROGRAMME}
SEMESTER 2
DATE: 20 October 2026  MODULE CODE: CRP2201  TITLE: Networks
"""

CLASS_LIST = f"""CLASS: BICT 1101F/ Semester 1
Programme: {PROGRAMME}
NO. ID NUMBER FULL NAME GENDER CODE DATE SIGNATURE
1 905004466 John Doe M BICT1101F 12/05/2026
"""

CLASS_LIST_SEMESTER_TWO = CLASS_LIST.replace("Semester 1", "Semester 2")

ATTENDANCE = """ATTENDANCE LIST
EXAMINATION TIMETABLE
1 905004466 John Doe M BICT1101F 12/05/2026
"""


class _Query:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def all(self):
        return list(self._rows)


class _Db:
    def __init__(self, rows):
        self._rows = rows

    def query(self, *args, **kwargs):
        return _Query(self._rows)


def _student(programme=PROGRAMME, id_number=None):
    return SimpleNamespace(
        programme=programme,
        id_number=id_number,
        phone_number="23225000000",
        registered_phone="23225000000",
        wa_id=None,
        otp_verified=True,
    )


def _doc(content, title, category="Exams"):
    return SimpleNamespace(content=content, title=title, category=category)


def test_is_exam_question_detects_schedule_phrases():
    for text in (
        "When is my exam schedule?",
        "exam timetable",
        "What are my exam dates?",
        "when are my exams",
    ):
        assert exam_lookup.is_exam_question(text)


def test_is_exam_question_ignores_other_exam_talk():
    for text in ("How do I pay exam fees?", "exam results", "when is the semester exam"):
        assert not exam_lookup.is_exam_question(text)


def test_answer_returns_only_the_matching_block():
    db = _Db([_doc(SCHEDULE, "Exam timetable 2025")])

    reply, intent, routing = exam_lookup.answer(db, _student(), "my exam schedule")

    assert (intent, routing) == ("exam_schedule", "exam")
    assert "CRP1101" in reply
    assert "CRP1102" in reply
    assert "BUS1101" not in reply
    assert reply.startswith("*Exam timetable")
    assert len(reply) <= reply_format.SCHEDULE_MAX_REPLY_CHARS


def test_answer_asks_for_programme_when_student_is_unknown():
    db = _Db([_doc(SCHEDULE, "Exam timetable 2025")])

    reply, intent, routing = exam_lookup.answer(
        db, _student(programme=None), "my exam schedule"
    )

    assert (intent, routing) == ("exam_schedule", "exam")
    assert "Which programme" in reply
    assert PROGRAMME in reply
    assert DIPLOMA in reply


def test_answer_reports_no_match_for_another_programme():
    db = _Db([_doc(SCHEDULE, "Exam timetable 2025")])

    reply, _, _ = exam_lookup.answer(
        db, _student(programme="Master of Business Administration")
    )

    assert "couldn't match" in reply.lower()


def test_answer_returns_notice_when_nothing_uploaded():
    reply, intent, routing = exam_lookup.answer(_Db([]), _student())

    assert reply == exam_lookup._NO_EXAM
    assert (intent, routing) == ("exam_schedule", "exam")


def test_attendance_list_is_never_used_as_a_schedule():
    db = _Db([_doc(ATTENDANCE, "Exam attendance list")])

    reply, _, _ = exam_lookup.answer(db, _student())

    assert reply == exam_lookup._NO_EXAM
    assert "905004466" not in reply


def test_semester_picks_the_right_block_for_the_student():
    class_doc = _doc(
        CLASS_LIST_SEMESTER_TWO, "BICT class list", category="Academics"
    )
    db = _Db([_doc(SEMESTER_SCHEDULE, "Exam timetable"), class_doc])

    reply, _, _ = exam_lookup.answer(db, _student(id_number="905004466"))

    assert "CRP2201" in reply
    assert "CRP1101" not in reply
    assert "Semester 2" in reply


def test_answer_hint_accepts_a_student_id():
    class_doc = _doc(CLASS_LIST, "BICT class list", category="Academics")
    db = _Db([_doc(SCHEDULE, "Exam timetable 2025"), class_doc])
    student = _student(programme=None)

    reply, intent, routing = exam_lookup.answer_hint(db, student, "905004466")

    assert student.id_number == "905004466"
    assert (intent, routing) == ("exam_schedule", "exam")
    assert "CRP1101" in reply
    assert "BUS1101" not in reply


def test_answer_hint_accepts_a_programme_name():
    db = _Db([_doc(SCHEDULE, "Exam timetable 2025")])
    student = _student(programme=None)

    reply, _, _ = exam_lookup.answer_hint(db, student, DIPLOMA)

    assert student.programme == DIPLOMA
    assert "BUS1101" in reply


def test_answer_hint_ignores_questions_and_unknown_text():
    db = _Db([_doc(SCHEDULE, "Exam timetable 2025")])
    student = _student(programme=None)

    assert exam_lookup.answer_hint(db, student, "what is my exam schedule?") is None
    assert exam_lookup.answer_hint(db, student, "hello there") is None


FINAL_EXAM = """Important Rules - All Students should take note of the following:
1. Punctuality is imperative.

2ND DRAFT TIMETABLE – FINAL EXAMINATIONS (SEMESTER 5&7)
MONDAY 18TH – FRIDAY 29TH JANUARY, 2027 (1ST SESSION)

Module & Module code
Venue
Class
Invigilator

DAY ONE
Monday
18th January ,2027
9:00 am -12:30 pm

Housing and Design (BAHSD 324)
BAIA
International Trade & Development (DECON 314)
BBIB
Library (Reading Section)
BAIA 3101
BBIB 3101

DAY TWO
Tuesday
19th January ,2027
9:00 am -12:30 pm

Wireless Network & Application (DCOMP 207)
BICT
Lab 1
BICT 2101
"""

FINAL_DOC = _doc(
    FINAL_EXAM, "2ND DRAFT TIMETABLE - 1ST SESSION - 5&7", category="Academics"
)


def test_final_exam_draft_is_recognised_as_schedule():
    assert exam_lookup._is_schedule_document(FINAL_DOC)


def test_final_exam_draft_is_selected_even_under_academics():
    db = _Db([FINAL_DOC])

    reply, intent, routing = exam_lookup.answer(
        db, _student(programme="BICT"), "my exam schedule"
    )

    assert (intent, routing) == ("exam_schedule", "exam")
    assert "DAY TWO" in reply
    assert "DCOMP 207" in reply
    assert "DAY ONE" not in reply


def test_final_exam_draft_asks_for_class_code_when_student_unknown():
    db = _Db([FINAL_DOC])

    reply, _, _ = exam_lookup.answer(db, _student(programme=None), "my exam dates")

    assert "class code" in reply.lower()


def test_final_exam_draft_reports_no_match_for_other_programme():
    db = _Db([FINAL_DOC])

    reply, _, _ = exam_lookup.answer(
        db, _student(programme="Master of Business Administration")
    )

    assert "couldn't match" in reply.lower()


def test_answer_hint_accepts_a_class_code_for_final_exam():
    db = _Db([FINAL_DOC])
    student = _student(programme=None)

    reply, intent, routing = exam_lookup.answer_hint(db, student, "BICT 2101")

    assert student.programme == "BICT 2101"
    assert (intent, routing) == ("exam_schedule", "exam")
    assert "DAY TWO" in reply
    assert "DCOMP 207" in reply


FINAL_MIXED = '''2ND DRAFT TIMETABLE - FINAL EXAMINATIONS (SEMESTER 5&7)
MONDAY 18TH - FRIDAY 29TH JANUARY, 2027 (1ST SESSION)

Module & Module code
Venue
Class
Invigilator

DAY THREE
Wednesday
20th January ,2027
9:00 am -12:30 pm

Software Testing and Reliability
(DCOMP 343)
BSEM
Network Design and Management
(DCOMP 324)
BICT
Library
(Reading Section)
Lecture Room 7
BSEM 3101
BSEM 3102
BICT 3101
'''

MIXED_DOC = _doc(
    FINAL_MIXED, '2ND DRAFT TIMETABLE - 2ND SESSION - SEM 1&3', category='Academics'
)


def test_day_section_lists_only_modules_for_the_students_class():
    db = _Db([MIXED_DOC])

    reply, intent, routing = exam_lookup.answer(
        db, _student(programme='BSEM 3101'), 'my exam schedule'
    )

    assert (intent, routing) == ('exam_schedule', 'exam')
    assert 'DCOMP 343' in reply
    assert 'DCOMP 324' not in reply
    assert 'BICT' not in reply


def test_day_section_lists_the_other_class_when_that_is_the_student():
    db = _Db([MIXED_DOC])

    reply, _, _ = exam_lookup.answer(
        db, _student(programme='BICT 3101'), 'my exam schedule'
    )

    assert 'DCOMP 324' in reply
    assert 'DCOMP 343' not in reply


def test_section_classes_never_match_parenthesised_module_codes():
    text = "Software Testing and Reliability\n(DCOMP 343)\nBSEM\nBSEM 3101\n"

    assert exam_lookup._section_matches(text, ["BSEM 3101"]) is True
    assert exam_lookup._section_matches(text, ["DCOMP 343"]) is False


def test_section_classes_do_not_mix_other_semesters():
    text = "Software Testing and Reliability\n(DCOMP 343)\nBSEM\nBSEM 3101\n"

    assert exam_lookup._section_matches(text, ["BSEM 3102"]) is False
    assert exam_lookup._section_matches(text, ["BSEM 2101"]) is False
