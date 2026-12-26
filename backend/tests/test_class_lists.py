from app.services import class_lists

SAMPLE = """SEMESTER 3 CLASS LIST - 2026/2027
PROGRAMME: BSc Software Engineering
1. John Doe 12345
2. Amina Kamara 12346

PROGRAMME: Diploma in Business Administration
1. Musa Sesay 22345

BACHELOR OF SCIENCE IN INFORMATION TECHNOLOGY
1. Fatima Bangura 32345
"""


def test_detects_semester_and_programmes():
    detected = class_lists.detect(SAMPLE)

    assert detected.semesters == (3,)
    assert "BSc Software Engineering" in detected.programmes
    assert "Diploma in Business Administration" in detected.programmes
    assert (
        "BACHELOR OF SCIENCE IN INFORMATION TECHNOLOGY" in detected.programmes
    )


def test_detects_multiple_semesters():
    body = "Semesters 1, 3 and 5\nFirst semester and 3rd semester"
    assert class_lists.detect_semesters(body) == (1, 3, 5)


def test_ambiguous_two_digit_semester_is_ignored():
    assert class_lists.detect_semesters("Semester: 31") == ()
    assert class_lists.detect_semesters("Semester(s): 31") == ()
    assert class_lists.detect_semesters("Semester: 13") == ()


def test_unambiguous_semester_values_are_parsed():
    assert class_lists.detect_semesters("Semester: 2") == (2,)
    assert class_lists.detect_semesters("Semester(s): 12") == (12,)


def test_deduplicates_repeated_programme_names():
    body = (
        "BSc Information Technology\n"
        "BSc Information Technology\n"
        "BSc Information Technology - Semester 3\n"
    )
    assert class_lists.detect_programmes(body) == ("BSc Information Technology",)


def test_ignores_table_rows_and_headings():
    body = "SEMESTER 3 CLASS LIST\n1. John Doe 12345\nIndex No Student Name\n"
    assert class_lists.detect_programmes(body) == ()


def test_enrich_prepends_header_for_class_lists():
    enriched, detected, applied = class_lists.enrich(
        SAMPLE, hint="Semester 3 class list"
    )

    assert applied is True
    assert detected.semesters == (3,)
    assert enriched.startswith("[Auto-detected metadata]")
    assert "Semester(s): 3" in enriched
    assert "Programme(s):" in enriched
    assert "PROGRAMME: BSc Software Engineering" in enriched


def test_enrich_detects_timetable_from_hint():
    enriched, _, applied = class_lists.enrich(
        "PROGRAMME: BSc IT\nSEMESTER 3", hint="Semester 3 timetable"
    )

    assert applied is True
    assert "Semester(s): 3" in enriched
    assert "Programme(s): BSc IT" in enriched


def test_enrich_uses_uploaded_list_hint_for_single_programme():
    body = (
        "DATE: MODULE CODE: TITLE OF EXAMINATION:\n"
        "CLASS: BABJ 1101F/ Semester 1\n"
        "Bachelor of Arts (Hons) in Broadcasting And Journalism"
    )
    enriched, detected, applied = class_lists.enrich(
        body, hint="BABJ-SEM-1 UPDATED LIST BABJ-SEM-1 UPDATED LIST.pdf"
    )

    assert applied is True
    assert detected.semesters == (1,)
    assert detected.programmes == (
        "Bachelor of Arts (Hons) in Broadcasting And Journalism",
    )
    assert enriched.startswith("[Auto-detected metadata]")


def test_enrich_leaves_ordinary_document_unchanged():
    body = "Tuition fees are due in September. Semester 3 results follow."
    enriched, _, applied = class_lists.enrich(body, hint="Fee Schedule")

    assert applied is False
    assert enriched == body


def test_is_student_record_detects_attendance_sheet():
    body = (
        "ATTENDANCE LIST\n"
        "NO. ID NUMBER FULL NAME GENDER CODE DATE SIGNATURE\n"
        "1 905005840 Victoria Sally Sesay Female REG-877693"
    )

    assert class_lists.is_student_record(body, title="BABJ-SEM-1 UPDATED LIST")


def test_is_student_record_detects_class_list_title():
    assert class_lists.is_student_record(
        "1 John Doe 12345\n2 Amina Kamara 12346", title="Semester 3 Class List"
    )


def test_is_student_record_ignores_exam_timetable():
    body = (
        "DRAFT TIMETABLE - 1ST SESSION- 5&7\n"
        "DATE: MODULE CODE: TITLE OF EXAMINATION:\n"
        "Important Rules - All Students should take note of the following:"
    )

    assert not class_lists.is_student_record(body, title="DRAFT TIMETABLE")


def test_looks_like_student_record_name_flags_titles_and_filenames():
    assert class_lists.looks_like_student_record_name("Semester 3 Class List")
    assert class_lists.looks_like_student_record_name(
        "", "BABJ-SEM-1 UPDATED LIST.pdf"
    )
    assert class_lists.looks_like_student_record_name(
        "Attendance List", "Attendance.xlsx"
    )
    assert not class_lists.looks_like_student_record_name(
        "Fee Schedule 2026", "fees.pdf"
    )
