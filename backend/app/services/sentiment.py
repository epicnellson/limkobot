"""Lightweight lexicon sentiment scorer for incoming student messages.

Produces a bounded score in [-1, 1] without an external dependency. A score at
or below ``DISTRESS_THRESHOLD`` marks the message for staff review in the
dashboard's flagged-conversations queue.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import settings

DISTRESS_THRESHOLD = float(settings.SENTIMENT_DISTRESS_THRESHOLD)
POSITIVE_THRESHOLD = 0.15
NEGATIVE_THRESHOLD = -0.15

_STRONG_NEGATIVE = frozenset(
    {
        "bad",
        "anger",
        "angry",
        "annoyed",
        "awful",
        "complaint",
        "complaints",
        "devastated",
        "disappointed",
        "disgusted",
        "fraud",
        "furious",
        "hate",
        "hopeless",
        "horrible",
        "refund",
        "refunds",
        "scam",
        "terrible",
        "worst",
    }
)

_MILD_NEGATIVE = frozenset(
    {
        "broken",
        "confused",
        "denied",
        "disappointing",
        "error",
        "fail",
        "failed",
        "failure",
        "frustrated",
        "frustrating",
        "ignored",
        "issue",
        "issues",
        "poor",
        "problem",
        "problems",
        "rejected",
        "rude",
        "sad",
        "slow",
        "stressed",
        "stuck",
        "unhelpful",
        "upset",
        "useless",
        "worried",
        "worry",
    }
)

_POSITIVE = frozenset(
    {
        "amazing",
        "appreciate",
        "awesome",
        "best",
        "congratulations",
        "excellent",
        "fine",
        "glad",
        "good",
        "grateful",
        "great",
        "happy",
        "helpful",
        "love",
        "nice",
        "ok",
        "okay",
        "perfect",
        "resolved",
        "satisfied",
        "success",
        "successful",
        "thank",
        "thanks",
        "welcome",
        "wonderful",
        "working",
    }
)

_NEGATIONS = frozenset(
    {
        "no",
        "not",
        "never",
        "cannot",
        "can't",
        "don't",
        "doesn't",
        "didn't",
        "isn't",
        "wasn't",
        "aren't",
        "weren't",
        "won't",
        "wouldn't",
        "shouldn't",
        "couldn't",
        "without",
    }
)

_INTENSIFIERS = frozenset(
    {"very", "really", "so", "extremely", "too", "completely", "totally"}
)

_TOKEN_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")


@dataclass(frozen=True)
class SentimentResult:
    score: float
    label: str
    flagged: bool
    severity: str | None = None


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").lower())


def score_message(text: str) -> SentimentResult:
    tokens = _tokens(text)
    positive = 0.0
    negative = 0.0
    negate_window = 0
    intensity = 1.0

    for token in tokens:
        if token in _NEGATIONS:
            negate_window = 2
            continue
        if token in _INTENSIFIERS:
            intensity = 1.5
            if negate_window:
                negate_window -= 1
            continue

        weight = 0.0
        if token in _STRONG_NEGATIVE:
            weight = -1.0
        elif token in _MILD_NEGATIVE:
            weight = -0.5
        elif token in _POSITIVE:
            weight = 0.5

        if weight:
            if negate_window:
                weight = -weight
            weight *= intensity
            if weight > 0:
                positive += weight
            else:
                negative += -weight

        intensity = 1.0
        if negate_window:
            negate_window -= 1

    total = positive + negative
    score = 0.0 if total == 0 else round((positive - negative) / (total + 1.0), 4)
    score = max(-1.0, min(1.0, score))

    flagged = score <= DISTRESS_THRESHOLD
    if flagged:
        label = "distressed"
        severity = "high"
    elif score <= NEGATIVE_THRESHOLD:
        label = "negative"
        severity = None
    elif score >= POSITIVE_THRESHOLD:
        label = "positive"
        severity = None
    else:
        label = "neutral"
        severity = None

    return SentimentResult(score=score, label=label, flagged=flagged, severity=severity)


def is_distress(text: str) -> bool:
    return score_message(text).flagged
