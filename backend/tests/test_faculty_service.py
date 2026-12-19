import pytest

from app.services import faculty_service


DEPARTMENTS = [
    {
        "code": "DICT",
        "name": "Department of Information Communication and Technology",
        "description": "",
        "hod_name": "Jane Kamara",
        "hod_contact": "",
        "year_leaders": "",
        "contact": "",
        "programmes": ["BSc Information Technology"],
    },
    {
        "code": "BMG",
        "name": "Department of Business Management and Globalization",
        "description": "",
        "hod_name": "",
        "hod_contact": "",
        "year_leaders": "",
        "contact": "",
        "programmes": [],
    },
]


@pytest.fixture
def departments(monkeypatch):
    monkeypatch.setattr(
        faculty_service, "load_departments", lambda db=None: DEPARTMENTS
    )
    return DEPARTMENTS


def test_question_reply_ignores_unrelated_text(monkeypatch):
    called = []
    monkeypatch.setattr(
        faculty_service, "load_departments", lambda db=None: called.append(1) or []
    )

    assert faculty_service.question_reply(None, "what are the fees?") is None
    assert called == []


def test_question_reply_without_data_points_to_support(monkeypatch):
    monkeypatch.setattr(faculty_service, "load_departments", lambda db=None: [])

    reply, intent, routing = faculty_service.question_reply(None, "faculty")

    assert (intent, routing) == ("faculty", "faculty")
    assert reply == faculty_service.NO_DATA_TEXT
    assert "SUPPORT" in reply


def test_hod_question_answers_from_directory(departments):
    reply, intent, routing = faculty_service.question_reply(
        None, "Who is the HOD of DICT?"
    )

    assert (intent, routing) == ("faculty", "faculty")
    assert "Jane Kamara" in reply
    assert "DICT" in reply


def test_missing_staff_details_are_reported_not_invented(departments):
    reply, _, _ = faculty_service.question_reply(None, "who is the HOD of BMG")

    assert "not available yet" in reply
    assert faculty_service.SUPPORT_HINT in reply


def test_department_question_lists_programmes(departments):
    reply, _, _ = faculty_service.question_reply(
        None, "what programmes does DICT offer"
    )

    assert "BSc Information Technology" in reply


def test_department_text_marks_missing_sections(departments):
    text = faculty_service.department_text(DEPARTMENTS[1])

    assert "Programmes: Not available yet" in text
    assert "Head of Department: Not available yet" in text
    assert "Year Leader(s): Not available yet" in text
    assert "Contact: Not available yet" in text


def test_unknown_department_lists_available_codes(departments):
    reply, _, _ = faculty_service.question_reply(None, "HOD of XYZ")

    assert "couldn't find that department" in reply
    assert "DICT" in reply
    assert "BMG" in reply


def test_generic_faculty_question_returns_directory(departments):
    reply, _, _ = faculty_service.question_reply(None, "faculty departments")

    assert "Faculties and departments:" in reply
    assert "DICT" in reply


def test_programme_question_without_department_falls_through_to_rag(departments):
    assert (
        faculty_service.question_reply(None, "What programmes do you offer?")
        is None
    )


def test_menu_reply_without_data(monkeypatch):
    monkeypatch.setattr(faculty_service, "load_departments", lambda db=None: [])

    assert faculty_service.menu_reply() == faculty_service.NO_DATA_TEXT
