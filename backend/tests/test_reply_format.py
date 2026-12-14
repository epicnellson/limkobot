"""Tests for shared reply formatting and structure invariants."""

from __future__ import annotations

from app.services import reply_format
from app.services import structured_info


def test_menu_block_is_numbered_and_multiline():
    block = reply_format.menu_block()
    assert block.startswith("Reply a number:\n")
    for option in reply_format.MENU_OPTIONS:
        assert f"\n{option}" in "\n" + block
    assert "1. Fees," not in block


def test_format_reply_normalises_markdown_for_whatsapp():
    dirty = "# Fees\n\n**Application fee:** NLE 250\n\n```\ncode\n```\n\n\nEnd"
    clean = reply_format.format_reply(dirty)
    assert "#" not in clean
    assert "**" not in clean
    assert "*Application fee:* NLE 250" in clean
    assert "```" not in clean
    assert "\n\n\n" not in clean


def test_format_reply_trims_blank_runs_and_trailing_spaces():
    clean = reply_format.format_reply("First   \n\n\n\nSecond\t\n")
    assert clean == "First\n\nSecond"


def test_format_reply_is_idempotent():
    text = reply_format.format_reply("Hello **there**\n\n\n\n1. Fees")
    assert reply_format.format_reply(text) == text


def test_format_reply_caps_on_sentence_boundary():
    text = ("Sentence one. " * 200).strip()
    clean = reply_format.format_reply(text)
    assert len(clean) <= reply_format.MAX_REPLY_CHARS


def test_cap_does_not_end_on_a_dangling_colon():
    text = "Lab hours: 10:00am to 3:" + ("9" * 2000)
    clean = reply_format.format_reply(text, max_chars=28)
    assert clean.endswith("…")
    assert not clean.rstrip("…").endswith(":")


def test_format_reply_empty_and_none():
    assert reply_format.format_reply(None) == ""
    assert reply_format.format_reply("") == ""


def test_format_for_routing_uses_default_cap_for_chat():
    text = ("Sentence. " * 300).strip()
    clean = reply_format.format_for_routing(text, "rag")

    assert len(clean) <= reply_format.MAX_REPLY_CHARS
    assert clean.endswith(".")


def test_format_for_routing_gives_schedules_a_larger_cap():
    rows = [f"ROW {index:03d} " + ("x" * 20) for index in range(80)]
    text = "*Exam timetable*\n\n" + "\n".join(rows)

    clean = reply_format.format_for_routing(text, "exam")

    assert len(clean) <= reply_format.SCHEDULE_MAX_REPLY_CHARS
    for row in rows:
        assert row in clean


def test_schedule_cap_cuts_on_a_line_boundary():
    rows = [f"ROW {index:03d} " + ("x" * 40) for index in range(120)]
    text = "\n".join(rows)

    clean = reply_format.format_for_routing(text, "timetable")

    assert "truncated" in clean
    body = clean.split("\n\n…")[0]
    for line in body.splitlines():
        assert line in rows


def test_structured_answers_have_header_blank_line(monkeypatch):
    text = "- Diploma in Information Technology\n- BSc (Hons) Software Engineering"
    monkeypatch.setattr(
        structured_info, "_load_documents", lambda db, fragments: [_Doc(text)]
    )
    reply = structured_info.answer(object(), "What programmes do you offer?")
    assert reply is not None
    assert ":\n\n• " in reply


class _Doc:
    def __init__(self, content: str):
        self.content = content
