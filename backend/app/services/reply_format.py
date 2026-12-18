"""Shared WhatsApp reply formatting.

Every outbound reply is passed through :func:`format_reply` so menus, bullets
and paragraphs look the same no matter whether the text came from a rule, the
knowledge base, the LLM or onboarding. WhatsApp understands ``*bold*`` only, so
Markdown decorations are normalised here.
"""

from __future__ import annotations

import re

MAX_REPLY_CHARS = 1600
# Timetables need room for every row; stay under WhatsApp's 4096-char text cap
# and never split a row.
SCHEDULE_MAX_REPLY_CHARS = 4000
SCHEDULE_ROUTINGS = frozenset({"exam", "timetable"})

MENU_OPTIONS = (
    "1. Fees",
    "2. Exam schedule",
    "3. Registration",
    "4. Programmes",
    "5. Support",
)

_FENCE_RE = re.compile(r"```[a-zA-Z0-9_-]*\n?")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_RULE_RE = re.compile(r"^\s*[-*_]{3,}\s*$", re.MULTILINE)
_QUOTE_RE = re.compile(r"^\s*>\s?", re.MULTILINE)


FLOW_END_TEXT = "Anything else I can help with? Type *menu* for options."


def menu_block() -> str:
    """Return the canonical numbered menu shown on first contact or on request."""
    return "Reply a number:\n" + "\n".join(MENU_OPTIONS)


def _normalise_markup(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _FENCE_RE.sub("", text)
    text = _HEADING_RE.sub("", text)
    text = _RULE_RE.sub("", text)
    text = _QUOTE_RE.sub("", text)
    # WhatsApp bold uses single asterisks; double asterisks would show literally.
    return text.replace("**", "*")


def _cap(
    text: str, max_chars: int = MAX_REPLY_CHARS, line_safe: bool = False
) -> str:
    if len(text) <= max_chars:
        return text

    cut = text[:max_chars]
    if line_safe:
        newline = cut.rfind("\n")
        if newline >= max_chars // 2:
            return (
                cut[:newline].rstrip()
                + "\n\n… (truncated — reply with your programme or student ID "
                "for the rest.)"
            )
    boundary = max(
        cut.rfind(". "),
        cut.rfind(".\n"),
        cut.rfind("!\n"),
        cut.rfind("?\n"),
    )
    if boundary >= max_chars // 2:
        return cut[: boundary + 1].rstrip()
    # No sentence boundary: cut on a word and drop a dangling colon/comma so a
    # truncated answer never ends like "10:00am to 3:".
    space = cut.rfind(" ")
    if space >= max_chars // 2:
        cut = cut[:space]
    return cut.rstrip(" \t:;,.-–—") + "…"


def format_reply(
    text: str | None,
    max_chars: int = MAX_REPLY_CHARS,
    line_safe: bool = False,
) -> str:
    """Normalise spacing/markup so the reply is tidy and readable in WhatsApp."""
    if not text:
        return ""

    lines: list[str] = []
    blank_run = 0
    for line in _normalise_markup(str(text)).split("\n"):
        line = line.rstrip()
        if line:
            lines.append(line)
            blank_run = 0
            continue
        blank_run += 1
        if blank_run <= 1:
            lines.append("")

    return _cap("\n".join(lines).strip(), max_chars=max_chars, line_safe=line_safe)


def format_for_routing(text: str | None, routing: str | None) -> str:
    """Format with a larger, row-safe cap for timetable/exam replies."""
    if routing in SCHEDULE_ROUTINGS:
        return format_reply(
            text, max_chars=SCHEDULE_MAX_REPLY_CHARS, line_safe=True
        )
    return format_reply(text)
