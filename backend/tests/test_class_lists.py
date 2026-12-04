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
