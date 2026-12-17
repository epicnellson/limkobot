from datetime import date
from types import SimpleNamespace

from app.services import timetable_lookup

SAMPLE = """[Auto-detected metadata]
Semester(s): 1
Programme(s): Bachelor of Science (Hons) in Information & Communication Technology
[/Auto-detected metadata]

DATE: MODULE CODE: TITLE OF EXAMINATION:
CLASS:  BICT 1101F/ Semester 1 NO. OF CANDIDATES PRESENT:
Bachelor of Science (Hons) in Information & Communication Technology
ATTENDANCE LIST
NO. ID NUMBER FULL NAME GENDER CODE DATE SIGNATURE
1 905004466 Mary Rashidatu Maiteh Mahoi Female REG-912516
"""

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
    def __init__(self, rows=None, docs=None):
        self._rows = rows or []
        self._docs = docs or []

    def query(self, model, *args, **kwargs):
        if getattr(model, "__name__", "") == "TimetableSlot":
            return _Query(self._rows)
        return _Query(self._docs)


def _student(**overrides):
    values = {
        "id_number": None,
        "programme": None,
        "onboarding_state": "complete",
        "otp_verified": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_detects_timetable_questions_but_not_exam_schedule():
    assert timetable_lookup.is_timetable_question("What is my timetable?")
    assert timetable_lookup.is_timetable_question("show me my class schedule")
    assert timetable_lookup.is_timetable_question("when are my lectures")
    assert not timetable_lookup.is_timetable_question("Can you tell me my exam schedule")
    assert not timetable_lookup.is_timetable_question("How much are the fees?")


def test_answer_formats_slots_using_structured_fields_and_raw_fallback():
    student = _student(programme="BICT 2101")

    reply, intent, routing = timetable_lookup.answer(_Db(rows=ROWS), student)

    assert intent == "timetable"
    assert routing == "timetable"
    assert "*BICT2101* timetable (Semester 5)" in reply
    assert reply.index("*Monday*") < reply.index("*Tuesday*")
    assert "8:30-11:30 - MATH30 - Probability (Studio 4)" in reply
    assert "14:30-17:30 - Software Engineering (Lab 2, Mr. Bangura)" in reply


def test_answer_derives_programme_code_from_class_lists_and_uses_bundled_data():
    student = _student(id_number="905004466")
    docs = [SimpleNamespace(content=SAMPLE, title="BICT-SEM-1 UPDATED LIST")]

    reply, intent, _ = timetable_lookup.answer(_Db(docs=docs), student, "my timetable")

    assert intent == "timetable"
    assert "BICT1101F" in reply
    assert student.programme.startswith("Bachelor of Science")


def test_answer_filters_to_a_named_day_and_reports_empty_days():
    student = _student(programme="BICT 2101")

    reply, _, _ = timetable_lookup.answer(_Db(rows=ROWS), student, "my timetable on monday")
    assert "*Monday*" in reply
    assert "*Tuesday*" not in reply

    empty, _, _ = timetable_lookup.answer(
        _Db(rows=ROWS), student, "my timetable on saturday"
    )
    assert "no classes on Saturday" in empty


def test_answer_explains_when_no_timetable_exists_for_programme():
    student = _student(programme="UNKNOWN 9999")

    reply, intent, _ = timetable_lookup.answer(_Db(), student, "my timetable")

    assert intent == "timetable"
    assert "do not have a timetable" in reply


def test_answer_returns_none_without_programme_or_id():
    assert timetable_lookup.answer(_Db(), _student(), "my timetable") is None


def test_latest_versions_prefers_newest_effective_and_skips_inactive():
    rows = [
        {
            "programme": "BICT2101",
            "semester": "5",
            "course_name": "Old",
            "effective_from": date(2024, 9, 1),
            "is_active": True,
        },
        {
            "programme": "BICT2101",
            "semester": "5",
            "course_name": "New",
            "effective_from": date(2025, 9, 1),
            "is_active": True,
        },
        {
            "programme": "BICT2101",
            "semester": "5",
            "course_name": "Gone",
            "effective_from": date(2026, 9, 1),
            "is_active": False,
        },
    ]

    kept = timetable_lookup._latest_versions(rows)

    assert [row["course_name"] for row in kept] == ["New"]


def test_detects_spaced_timetable_spellings():
    assert timetable_lookup.is_timetable_question("what is my time table?")
    assert timetable_lookup.is_timetable_question("show my time-table")
    assert timetable_lookup.is_timetable_question("what classes do I have today")


def test_answer_from_text_uses_a_typed_programme_code_and_semester():
    reply, intent, routing = timetable_lookup.answer_from_text(
        _Db(rows=ROWS), _student(), "BICT 2101, Semester 5"
    )

    assert "BICT2101" in reply
    assert "Software Engineering" in reply
    assert (intent, routing) == ("timetable", "timetable")


def test_ocr_noise_is_removed_from_course_room_and_lecturer():
    slots = [
        {
            "course_name": "Character Animation DMIJkT?23 emota Ta en 3",
            "room": "Lab 1",
            "lecturer": "",
        },
        {
            "course_name": "Mre Ademola Tajudden 3",
            "room": "Virtual Reality",
            "lecturer": "",
        },
        {
            "course_name": "IT Project Management COM?319 Salima onorma Bah",
            "room": "Classroom Mr. Oluwatosin B. Ayonnde",
            "lecturer": "Mr. AJusine Jaboh 3",
        },
    ]

    lines = [timetable_lookup._slot_line({"time": "8:30-11:30", **slot}) for slot in slots]

    assert lines[0] == "8:30-11:30 - Character Animation (Lab 1)"
    assert lines[1] == "8:30-11:30 - Virtual Reality (Mr. Ademola Tajudden)"
    assert lines[2] == "8:30-11:30 - IT Project Management (Classroom, Mr. Alusine Jaboh)"


def test_course_codes_in_parentheses_and_female_titles_are_preserved():
    line = timetable_lookup._slot_line(
        {
            "time": "14:30-17:30",
            "course_name": "Civic Education (SCM1013)",
            "room": "ClsR3",
            "lecturer": "Ms. Swill",
        }
    )

    assert line == "14:30-17:30 - Civic Education (SCM1013) (ClsR3, Ms. Swill)"


def test_bundled_timetable_includes_new_programmes_and_merged_sessions():
    rows = timetable_lookup._load_json()
    for code in [
        "BAIA1101F",
        "DAT1101F",
        "DMAB1101F",
        "DGDT2101",
        "BABJ1101F",
        "BBIB1101F",
        "DIB1101F",
        "BDPD2101",
        "BAPC2101",
        "DAF1101F",
        "BBAF1101F",
        "FlutterDev",
        "Stackup",
    ]:
        assert timetable_lookup._match(rows, timetable_lookup._norm(code)), code

    dat_slots = [
        timetable_lookup._slot_line(row)
        for row in timetable_lookup._match(rows, "DAT2101")
    ]
    assert any(
        line.startswith("8:30-14:30 - Architecture Design (DAD315)")
        for line in dat_slots
    )
