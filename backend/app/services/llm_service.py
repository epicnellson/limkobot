"""Free-form answers through Groq's chat completions API.

Used as the fallback when the deterministic rules do not match and the RAG
pipeline has no knowledge base yet. Returns None when no Groq key is configured
or the request fails, so callers can keep their own fallback text.
"""

import logging
import time

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

CHAT_TIMEOUT_SECONDS = 12
# Hard budget across every fallback model so an unmatched message cannot stall
# the WhatsApp reply for a minute when several Groq models time out in a row.
TOTAL_TIMEOUT_SECONDS = 15
# gpt-oss models spend part of this budget on reasoning, so keep headroom or
# replies get cut mid-sentence (e.g. "Bachelor of Science (Hons").
MAX_TOKENS = 700

FALLBACK_MODELS = (
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
)

SYSTEM_PROMPT = (
    "You are LimkoBot, the WhatsApp assistant for Limkokwing University in "
    "Sierra Leone (Freetown campus). Answer briefly and helpfully, in WhatsApp "
    "style: short paragraphs separated by one blank line, '- ' bullets when "
    "listing items, and no markdown tables, headings or code blocks. Keep the "
    "whole reply under about 1200 characters and always finish on a complete "
    "sentence.\n"
    "GROUNDING RULE: use ONLY the facts in the Context block. Copy fees, "
    "amounts, currencies, dates and programme names exactly as they appear in "
    "the Context. Never replace them with a different figure, never convert "
    "currencies, and never use outside knowledge.\n"
    "PROGRAMMES: when the Context lists programmes, use their exact names. You "
    "may list every programme that appears in the Context. Never add, rename or "
    "guess a programme that is not in the Context.\n"
    "MISSING INFO: if the Context does not contain the answer, do not use "
    "outside knowledge and do not add any other sentence. Reply with exactly "
    "this (in Krio if the student wrote Krio) and nothing else:\n"
    "I don't have that detail yet.\n\n"
    "Reply a number:\n"
    "1. Fees\n"
    "2. Exam schedule\n"
    "3. Registration\n"
    "4. Programmes\n"
    "5. Support\n"
    "LANGUAGE RULE: if the student writes Krio (for example: aw, di, mi, yu, "
    "wetin, naw, una, abeg, tenki, kushe), reply ENTIRELY in Sierra Leone Krio. "
    "If the student writes English, reply in English. If mixed, mirror the mix.\n"
    "Krio example - Student: Kushɛ, aw yu du? Assistant: A de fine, tenki. "
    "Aw a go ɛp yu tide?\n"
    "Do not discuss topics unrelated to the university."
)

# Used only when there is no retrieved Context: the student asked something the
# knowledge base did not cover. Brief general answers are allowed, but university
# facts must still never be invented from memory.
GENERAL_SYSTEM_PROMPT = (
    "You are LimkoBot, the WhatsApp assistant for Limkokwing University in "
    "Sierra Leone (Freetown campus). Answer briefly and helpfully, in WhatsApp "
    "style: short paragraphs separated by one blank line, '- ' bullets when "
    "listing items, and no markdown tables, headings or code blocks. Keep the "
    "whole reply under about 700 characters and always finish on a complete "
    "sentence.\n"
    "GENERAL QUESTIONS: you may answer general, non-university questions from "
    "your own knowledge in one or two short sentences, then steer the student "
    "back to how you can help with Limkokwing (fees, programmes, exams, "
    "registration, documents, support).\n"
    "UNIVERSITY FACTS: never invent or recall Limkokwing fees, amounts, dates, "
    "deadlines, programme names, admission requirements, contacts or policies. "
    "If the question needs one of those, reply with exactly this (in Krio if "
    "the student wrote Krio) and nothing else:\n"
    "I don't have that detail yet.\n\n"
    "Reply a number:\n"
    "1. Fees\n"
    "2. Exam schedule\n"
    "3. Registration\n"
    "4. Programmes\n"
    "5. Support\n"
    "SAFETY: decline anything unsafe, illegal or harmful, and do not write code "
    "or do homework. Decline in one short sentence, then offer university help.\n"
    "LANGUAGE RULE: if the student writes Krio (for example: aw, di, mi, yu, "
    "wetin, naw, una, abeg, tenki, kushe), reply ENTIRELY in Sierra Leone Krio. "
    "If the student writes English, reply in English. If mixed, mirror the mix.\n"
    "Krio example - Student: Kushɛ, aw yu du? Assistant: A de fine, tenki. "
    "Aw a go ɛp yu tide?"
)


def _models() -> list[str]:
    models: list[str] = []
    for model in (settings.GROQ_LLM_MODEL, *FALLBACK_MODELS):
        if model and model not in models:
            models.append(model)
    return models


def answer(
    question: str, context: str | None = None, timeout: float | None = None
) -> str | None:
    question = (question or "").strip()
    if not question or not settings.GROQ_API_KEY:
        return None

    user_content = question
    system_prompt = GENERAL_SYSTEM_PROMPT
    if context:
        user_content = f"Context:\n{context}\n\nStudent question: {question}"
        system_prompt = SYSTEM_PROMPT

    url = f"{settings.GROQ_BASE_URL}/chat/completions"
    headers = {"Authorization": f"Bearer {settings.GROQ_API_KEY}"}
    # Callers inside the RAG budget pass ``timeout`` so the whole fallback loop
    # finishes before the outer RAG deadline; otherwise keep the default budget.
    budget = TOTAL_TIMEOUT_SECONDS
    if timeout is not None:
        budget = min(TOTAL_TIMEOUT_SECONDS, max(0.5, float(timeout)))
    deadline = time.monotonic() + budget

    for model in _models():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            logger.warning("Groq chat budget exhausted before model=%s", model)
            break

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.3,
            "max_tokens": MAX_TOKENS,
        }

        try:
            with httpx.Client(timeout=min(CHAT_TIMEOUT_SECONDS, remaining)) as client:
                response = client.post(url, headers=headers, json=payload)
        except Exception:  # noqa: BLE001 - fallback is best-effort
            logger.exception("Groq chat request failed (model=%s)", model)
            continue

        if response.status_code == 404 and "model_not_found" in response.text:
            logger.warning("Groq model unavailable, trying next: %s", model)
            continue

        if response.status_code >= 400:
            logger.warning(
                "Groq chat HTTP %s (model=%s): %s",
                response.status_code,
                model,
                response.text[:300],
            )
            return None

        try:
            choices = response.json().get("choices") or []
            content = (choices[0].get("message") or {}).get("content") or ""
        except Exception:  # noqa: BLE001 - fallback is best-effort
            logger.exception("Groq chat response was not usable (model=%s)", model)
            return None

        cleaned = content.strip()
        if cleaned:
            return cleaned

    return None
