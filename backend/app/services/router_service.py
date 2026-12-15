"""Optional LLM intent/entity router.

Disabled by default: ``LLM_ROUTER_ENABLED=true`` turns a single JSON-mode Groq
call into a structured routing decision used only after the deterministic
pipeline (menu, follow-up, Krio, keyword rules, RAG) has not answered. Any
failure, timeout, or invalid JSON returns ``None`` so the caller keeps its
existing fallback path.
"""

from __future__ import annotations

import logging

from app.config import settings
from app.services import llm_service, prompts

logger = logging.getLogger(__name__)


def classify(
    message_text: str,
    *,
    current_datetime: str | None = None,
    student_profile: str | None = None,
    pending_intent: str | None = None,
    conversation_history: str | None = None,
    message_type: str = "text",
    timeout: float | None = None,
) -> prompts.RouterDecision | None:
    text = (message_text or "").strip()
    if not text or not settings.LLM_ROUTER_ENABLED:
        return None
    if not settings.GROQ_API_KEY:
        return None

    messages = prompts.build_router_messages(
        text,
        current_datetime=current_datetime,
        student_profile=student_profile,
        pending_intent=pending_intent,
        conversation_history=conversation_history,
        message_type=message_type,
    )
    raw = llm_service.chat_completion(
        messages,
        temperature=0.0,
        max_tokens=400,
        json_mode=True,
        timeout=timeout or float(settings.LLM_ROUTER_TIMEOUT_SECONDS),
    )
    decision = prompts.parse_router_decision(raw)
    if decision is None:
        logger.info("Router returned no usable decision text_chars=%d", len(text))
    return decision
