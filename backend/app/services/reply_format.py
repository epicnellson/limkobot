"""Shared WhatsApp reply formatting.

Every outbound reply is passed through :func:`format_reply` so menus, bullets
and paragraphs look the same no matter whether the text came from a rule, the
knowledge base, the LLM or onboarding. WhatsApp understands ``*bold*`` only, so
Markdown decorations are normalised here.
"""

from __future__ import annotations

import re

MAX_REPLY_CHARS = 1600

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


def menu_block() -> str:
    """Return the canonical numbered menu used at the end of helpful replies."""
    return "Reply a number:\n" + "\n".join(MENU_OPTIONS)


def _normalise_markup(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _FENCE_RE.sub("", text)
    text = _HEADING_RE.sub("", text)
    text = _RULE_RE.sub("", text)
    text = _QUOTE_RE.sub("", text)
    # WhatsApp bold uses single asterisks; double asterisks would show literally.
    return text.replace("**", "*")


def _cap(text: str) -> str:
    if len(text) <= MAX_REPLY_CHARS:
        return text

    cut = text[:MAX_REPLY_CHARS]
    boundary = max(
        cut.rfind(". "),
        cut.rfind(".\n"),
        cut.rfind("!\n"),
        cut.rfind("?\n"),
    )
    if boundary >= MAX_REPLY_CHARS // 2:
        return cut[: boundary + 1].rstrip()
    return cut.rstrip() + "…"


def format_reply(text: str | None) -> str:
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

    return _cap("\n".join(lines).strip())
