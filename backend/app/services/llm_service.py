"""Free-form answers through Groq's chat completions API.

Used as the fallback when the deterministic rules do not match and the RAG
pipeline has no knowledge base yet. Returns None when no Groq key is configured
or the request fails, so callers can keep their own fallback text.
"""

import logging
import time

import httpx

from app.config import settings
from app.services import prompts

logger = logging.getLogger(__name__)

CHAT_TIMEOUT_SECONDS = 12
# Hard budget across every fallback model so an unmatched message cannot stall
# the WhatsApp reply for a minute when several Groq models time out in a row.
TOTAL_TIMEOUT_SECONDS = 15
# gpt-oss models spend part of this budget on reasoning, so keep headroom or
# replies get cut mid-sentence (e.g. "Bachelor of Science (Hons").
MAX_TOKENS = 700

# Kept as module attributes for the existing tests and callers; both now render
# the same production prompt so the grounded and general paths cannot drift.
SYSTEM_PROMPT = prompts.SYSTEM_PROMPT
GENERAL_SYSTEM_PROMPT = prompts.SYSTEM_PROMPT

FALLBACK_MODELS = (
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
)


def _models() -> list[str]:
    models: list[str] = []
    for model in (settings.GROQ_LLM_MODEL, *FALLBACK_MODELS):
        if model and model not in models:
            models.append(model)
    return models


def chat_completion(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.3,
    max_tokens: int = MAX_TOKENS,
    json_mode: bool = False,
    timeout: float | None = None,
) -> str | None:
    """Return the first usable completion or ``None`` after the model fallbacks."""
    if not messages or not settings.GROQ_API_KEY:
        return None

    url = f"{settings.GROQ_BASE_URL}/chat/completions"
    headers = {"Authorization": f"Bearer {settings.GROQ_API_KEY}"}
    # Callers inside the RAG budget pass ``timeout`` so the whole fallback loop
    # finishes before the outer deadline; otherwise keep the default budget.
    budget = TOTAL_TIMEOUT_SECONDS
    if timeout is not None:
        budget = min(TOTAL_TIMEOUT_SECONDS, max(0.5, float(timeout)))
    deadline = time.monotonic() + budget

    for model in _models():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            logger.warning("Groq chat budget exhausted before model=%s", model)
            break

        attempts = (True, False) if json_mode else (False,)
        for wants_json in attempts:
            payload = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if wants_json:
                payload["response_format"] = {"type": "json_object"}

            try:
                with httpx.Client(timeout=min(CHAT_TIMEOUT_SECONDS, remaining)) as client:
                    response = client.post(url, headers=headers, json=payload)
            except Exception:  # noqa: BLE001 - fallback is best-effort
                logger.exception("Groq chat request failed (model=%s)", model)
                break

            if response.status_code == 404 and "model_not_found" in response.text:
                logger.warning("Groq model unavailable, trying next: %s", model)
                break

            if response.status_code == 400 and wants_json:
                # Older/other Groq models reject response_format; retry plainly.
                logger.info("Groq model rejected JSON mode, retrying: %s", model)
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
            break

    return None


def answer(
    question: str,
    context: str | None = None,
    timeout: float | None = None,
    *,
    current_datetime: str | None = None,
    student_profile: str | None = None,
    pending_intent: str | None = None,
    conversation_history: str | None = None,
    lookup_result: str | None = None,
    detected_intent: str | None = None,
    message_type: str = "text",
) -> str | None:
    question = (question or "").strip()
    if not question:
        return None

    messages = prompts.build_answer_messages(
        question,
        context=context,
        current_datetime=current_datetime,
        student_profile=student_profile,
        pending_intent=pending_intent,
        conversation_history=conversation_history,
        lookup_result=lookup_result,
        detected_intent=detected_intent,
        message_type=message_type,
    )
    return chat_completion(messages, timeout=timeout)
