"""Tests for deterministic fee/programme extraction from knowledge-base text."""

from __future__ import annotations

import pytest

from app.services import structured_info

FEE_TEXT = """
Undergraduate and certificate programmes: NLE 11,520 per semester, NLE 23,040 per year
- BA (Hons) Broadcasting and Journalism
Diploma programmes: NLE 9,600 per semester, NLE 19,200 per year
The application form fee is NLE 250 and verification of results is NLE 50.
"""


class _Doc:
    def __init__(self, content: str):
        self.content = content


def test_fee_lines_picks_amounts_and_skips_names():
    lines = structured_info._fee_lines(FEE_TEXT)
    assert any("11,520" in line for line in lines)
    assert any("9,600" in line for line in lines)
    assert any("application form" in line.lower() for line in lines)
    assert not any("Broadcasting" in line for line in lines)


def test_programme_lines_picks_bullets_and_numbered():
    text = "- Diploma in Information Technology\n1. BSc (Hons) Software Engineering\nplain line"
    lines = structured_info._programme_lines(text)
    assert "Diploma in Information Technology" in lines
    assert "BSc (Hons) Software Engineering" in lines
    assert "plain line" not in lines


def test_bullets_dedupe_and_cap():
    bullets = structured_info._bullets(["A", "a", "B", "C"], limit=2)
    assert bullets == ["• A", "• B"]


def test_answer_none_for_unrelated_query():
    assert structured_info.answer(object(), "where is the campus located") is None


def test_answer_fee_from_documents(monkeypatch):
    monkeypatch.setattr(
        structured_info, "_load_documents", lambda db, fragments: [_Doc(FEE_TEXT)]
    )
    reply = structured_info.answer(object(), "How much is tuition?")
    assert reply is not None
    assert "11,520" in reply
    assert "23,040" in reply
    assert "NLE 250" in reply


def test_answer_programmes_from_documents(monkeypatch):
    text = "- Diploma in Information Technology\n- BSc (Hons) Software Engineering"
    monkeypatch.setattr(
        structured_info, "_load_documents", lambda db, fragments: [_Doc(text)]
    )
    reply = structured_info.answer(object(), "What programmes do you offer?")
    assert reply is not None
    assert "Diploma in Information Technology" in reply
    assert "BSc (Hons) Software Engineering" in reply


@pytest.mark.parametrize(
    "query",
    [
        "full list of programmes and courses offered",
        "Can I know the different courses Limkokwing offer",
        "Can I know the different programs Limkokwing offer",
        "list all the courses offered at Limkokwing University",
        "show me the programmes available at the university",
        "what types of courses do you offer",
    ],
)
def test_programme_list_questions_use_structured_list(monkeypatch, query):
    text = "- Diploma in Information Technology\n- BSc (Hons) Software Engineering"
    monkeypatch.setattr(
        structured_info, "_load_documents", lambda db, fragments: [_Doc(text)]
    )
    reply = structured_info.answer(object(), query)
    assert reply is not None
    assert "Diploma in Information Technology" in reply
    assert "BSc (Hons) Software Engineering" in reply


def test_numbered_programme_catalogue_drops_descriptions():
    text = (
        "1. BA (Hons) Broadcasting and Journalism. A practical programme in media.\n"
        "2. BSc (Hons) Business Information Technology.\n"
    )
    lines = structured_info._programme_lines(text)
    assert lines == [
        "BA (Hons) Broadcasting and Journalism",
        "BSc (Hons) Business Information Technology",
    ]


def test_full_programme_list_is_not_truncated(monkeypatch):
    names = [f"Bachelor of Science (Hons) in Programme {n}" for n in range(1, 25)]
    text = "\n".join(
        f"{i}. {name}. A comprehensive programme of study." for i, name in enumerate(names, 1)
    )
    monkeypatch.setattr(
        structured_info, "_load_documents", lambda db, fragments: [_Doc(text)]
    )
    reply = structured_info.answer(object(), "full list of programmes and courses offered")
    assert reply is not None
    assert all(name in reply for name in names)
    assert len(reply) <= 1600


def test_answer_fee_personalises_degree_tier(monkeypatch):
    monkeypatch.setattr(
        structured_info, "_load_documents", lambda db, fragments: [_Doc(FEE_TEXT)]
    )
    reply = structured_info.answer(
        object(),
        "How much is my tuition?",
        programme="Bachelor of Science (Hons) in Information Technology",
    )
    assert reply.startswith("Your fees for Bachelor of Science")
    assert "11,520" in reply
    assert "23,040" in reply
    assert "9,600" not in reply


def test_answer_fee_personalises_diploma_tier(monkeypatch):
    monkeypatch.setattr(
        structured_info, "_load_documents", lambda db, fragments: [_Doc(FEE_TEXT)]
    )
    reply = structured_info.answer(
        object(),
        "How much is my tuition?",
        programme="Diploma in Information Technology",
    )
    assert reply.startswith("Your fees for Diploma in Information Technology")
    assert "9,600" in reply
    assert "19,200" in reply
    assert "11,520" not in reply


def test_answer_fee_explicit_diploma_overrides_degree_student(monkeypatch):
    monkeypatch.setattr(
        structured_info, "_load_documents", lambda db, fragments: [_Doc(FEE_TEXT)]
    )
    reply = structured_info.answer(
        object(),
        "How much are the fees for diploma?",
        programme="Bachelor of Science (Hons) in Information Technology",
    )
    assert reply.startswith("Diploma programme fees")
    assert "Your fees for" not in reply
    assert "9,600" in reply
    assert "11,520" not in reply


def test_answer_fee_explicit_degree_overrides_diploma_student(monkeypatch):
    monkeypatch.setattr(
        structured_info, "_load_documents", lambda db, fragments: [_Doc(FEE_TEXT)]
    )
    reply = structured_info.answer(
        object(),
        "How much are the degree fees?",
        programme="Diploma in Information Technology",
    )
    assert reply.startswith("Degree and certificate programme fees")
    assert "11,520" in reply
    assert "9,600" not in reply


def test_answer_fee_both_tiers_when_asked_for_both(monkeypatch):
    monkeypatch.setattr(
        structured_info, "_load_documents", lambda db, fragments: [_Doc(FEE_TEXT)]
    )
    reply = structured_info.answer(
        object(),
        "How much are the fees for diploma and degree programmes?",
        programme="Bachelor of Science (Hons) in Information Technology",
    )
    assert "11,520" in reply
    assert "9,600" in reply


@pytest.mark.parametrize(
    "query",
    ["any other programmes", "what other programmes", "others", "the rest", "more"],
)
def test_more_programmes_request_detected(query):
    assert structured_info.is_more_programmes_request(query) is True


@pytest.mark.parametrize(
    "query", ["What programmes do you offer?", "How much are the fees?", "more info about fees"]
)
def test_more_programmes_request_not_triggered_by_normal_questions(query):
    assert structured_info.is_more_programmes_request(query) is False
