import json

from app.config import settings
from app.services import llm_service


def test_answer_returns_none_without_groq_key(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")

    assert llm_service.answer("Aw much di fees?") is None


def test_answer_returns_none_for_blank_question(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")

    assert llm_service.answer("   ") is None


class _FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, responses):
        self.responses = responses
        self.payloads = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, headers=None, json=None):
        self.payloads.append(json)
        return self.responses.pop(0)


def test_answer_falls_back_when_model_is_missing(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "GROQ_LLM_MODEL", "llama-3.3-70b-versatile")
    missing = _FakeResponse(
        404,
        {"error": {"message": "model_not_found", "code": "model_not_found"}},
    )
    ok = _FakeResponse(
        200,
        {"choices": [{"message": {"content": " Di application fee na NLE 250."}}]},
    )
    fake = _FakeClient([missing, ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    assert llm_service.answer("Aw much di fees?") == "Di application fee na NLE 250."
    assert fake.payloads[0]["model"] == "llama-3.3-70b-versatile"
    assert fake.payloads[1]["model"] == "openai/gpt-oss-120b"


def test_answer_honors_caller_timeout_budget(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    captured = {}
    ok = _FakeResponse(
        200, {"choices": [{"message": {"content": "Hello there."}}]}
    )

    class _CapturingClient(_FakeClient):
        def __init__(self, timeout=None):
            super().__init__([ok])
            captured["timeout"] = timeout

    monkeypatch.setattr(llm_service.httpx, "Client", _CapturingClient)

    assert llm_service.answer("Aw much di fees?", timeout=2) == "Hello there."
    assert captured["timeout"] is not None
    assert 0 < captured["timeout"] <= 2


def test_system_prompt_is_grounded_and_has_no_wrong_fee():
    prompt = llm_service.SYSTEM_PROMPT

    assert "USD 100" not in prompt
    assert "NLE 250" not in prompt
    assert "use ONLY it for university facts" in prompt
    assert "Never convert currencies" in prompt
    assert "Never invent fees" in prompt
    assert "list at most five" not in prompt


def test_system_prompt_forbids_extra_sentences_on_missing_info():
    prompt = llm_service.SYSTEM_PROMPT

    assert "I don't have that detail yet." in prompt
    assert "Reply a number:" in prompt


def test_system_prompt_forbids_inventing_links_or_claimed_sends():
    prompt = llm_service.SYSTEM_PROMPT

    assert "Never invent URLs, download links, portal pages or attachment names" in prompt
    assert "never claim you emailed or uploaded a file" in prompt
    assert "the file is attached here" in prompt


def test_language_rule_keeps_the_whole_reply_in_one_language():
    prompt = llm_service.SYSTEM_PROMPT

    assert "write your ENTIRE reply" in prompt
    assert "Never switch to English partway through the reply" in prompt
    assert "If mixed, mirror the mix" not in prompt


def test_language_rule_is_clean_and_keeps_english_replies_in_english():
    prompt = llm_service.SYSTEM_PROMPT

    assert "É" not in prompt
    assert "kushɛ" in prompt
    assert "fɔ ɛp" in prompt
    assert "If the student writes only English, reply in English" in prompt
    assert "do not reply in Krio" in prompt


def test_answer_without_context_uses_general_prompt(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    ok = _FakeResponse(200, {"choices": [{"message": {"content": "Four."}}]})
    fake = _FakeClient([ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    assert llm_service.answer("What is 2+2?") == "Four."
    sent = fake.payloads[0]["messages"][0]["content"]
    assert sent == llm_service.GENERAL_SYSTEM_PROMPT


def test_answer_with_context_keeps_the_grounded_prompt(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    ok = _FakeResponse(200, {"choices": [{"message": {"content": "NLE 250."}}]})
    fake = _FakeClient([ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    llm_service.answer("Aw much di fees?", context="Application fee: NLE 250")
    sent = fake.payloads[0]["messages"][0]["content"]
    assert sent == llm_service.SYSTEM_PROMPT


def test_general_prompt_never_invents_university_facts():
    prompt = llm_service.GENERAL_SYSTEM_PROMPT

    assert "Never invent" in prompt
    assert "NLE 250" not in prompt
    assert "1. Fees" in prompt
    assert "steer back to how you can help" in prompt


def test_answer_injects_verified_profile_and_pending_intent(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    ok = _FakeResponse(200, {"choices": [{"message": {"content": "Your class."}}]})
    fake = _FakeClient([ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    llm_service.answer(
        "what class am i in",
        student_profile="Name: Mary; Programme: BICT; Semester: 1",
        pending_intent="my_class",
    )
    user = fake.payloads[0]["messages"][1]["content"]

    assert "Name: Mary; Programme: BICT; Semester: 1" in user
    assert "Pending intent/state: my_class" in user
    assert "Current date/time:" in user


def test_answer_image_returns_none_without_groq_key(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")

    assert llm_service.answer_image(b"img", "image/jpeg") is None


def test_answer_image_rejects_oversized_and_non_image(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")

    assert llm_service.answer_image(b"x" * (llm_service.MAX_IMAGE_BYTES + 1), "image/jpeg") is None
    assert llm_service.answer_image(b"pdf", "application/pdf") is None
    assert llm_service.answer_image(b"", "image/jpeg") is None


def test_answer_image_sends_data_url_to_vision_model(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    ok = _FakeResponse(
        200, {"choices": [{"message": {"content": "The fee is NLE 250."}}]}
    )
    fake = _FakeClient([ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    result = llm_service.answer_image(
        b"png-bytes", "image/png", "What does this fee table say?"
    )

    assert result == "The fee is NLE 250."
    payload = fake.payloads[0]
    assert payload["model"] == settings.GROQ_VISION_MODEL
    assert payload["temperature"] == 0.2
    user_content = payload["messages"][1]["content"]
    assert user_content[0]["type"] == "text"
    assert "What does this fee table say?" in user_content[0]["text"]
    assert user_content[-1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64,cG5nLWJ5dGVz"},
    }


def test_answer_image_falls_back_across_vision_models(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "GROQ_VISION_MODEL", "vision-primary")
    missing = _FakeResponse(
        404,
        {"error": {"message": "model_not_found", "code": "model_not_found"}},
    )
    ok = _FakeResponse(
        200, {"choices": [{"message": {"content": "It is a timetable."}}]}
    )
    fake = _FakeClient([missing, ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    assert llm_service.answer_image(b"img", "image/webp") == "It is a timetable."
    assert fake.payloads[0]["model"] == "vision-primary"
    assert fake.payloads[1]["model"] == llm_service.VISION_FALLBACK_MODELS[0]


def test_vision_models_include_qwen_fallback(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_VISION_MODEL", "old-vision-model")
    models = llm_service._vision_models()
    assert models == [
        "old-vision-model",
        *llm_service.VISION_FALLBACK_MODELS,
    ]
    assert "qwen/qwen3.8-27b" in models
    assert models.index("qwen/qwen3.8-27b") == 1


def test_extract_image_text_transcribes_with_vision_model(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    ok = _FakeResponse(
        200, {"choices": [{"message": {"content": "  Fees: NLE 250  "}}]}
    )
    fake = _FakeClient([ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    result = llm_service.extract_image_text(b"png-bytes", "image/png")

    assert result == "Fees: NLE 250"
    payload = fake.payloads[0]
    assert payload["temperature"] == 0.0
    assert payload["messages"][1]["content"][-1]["image_url"]["url"].startswith(
        "data:image/png;base64,"
    )


def test_extract_image_text_returns_none_when_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    assert llm_service.extract_image_text(b"img", "image/png") is None

    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    assert llm_service.extract_image_text(b"img", "application/pdf") is None
    assert (
        llm_service.extract_image_text(
            b"x" * (llm_service.MAX_IMAGE_BYTES + 1), "image/png"
        )
        is None
    )


def test_answer_image_includes_history_and_profile(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    ok = _FakeResponse(200, {"choices": [{"message": {"content": "Yes."}}]})
    fake = _FakeClient([ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    llm_service.answer_image(
        b"img",
        "image/jpeg",
        "Is this right?",
        current_datetime="2026-12-16 13:00",
        student_profile="Name: Mary; Programme: BICT",
        pending_intent="fees",
        conversation_history="Student: How much are fees?\nLimkoBot: Application is NLE 250.",
    )

    context = fake.payloads[0]["messages"][1]["content"][0]["text"]
    assert "2026-12-16 13:00" in context
    assert "Name: Mary; Programme: BICT" in context
    assert "Pending intent/state: fees" in context
    assert "Application is NLE 250." in context


def test_answer_retries_once_on_rate_limit(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "LLM_429_MAX_WAIT_SECONDS", 0.01)
    rate_limited = _FakeResponse(429, {"error": {"message": "rate limited"}})
    ok = _FakeResponse(200, {"choices": [{"message": {"content": "Hi."}}]})
    fake = _FakeClient([rate_limited, ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    assert llm_service.answer("Hello?") == "Hi."
    assert len(fake.payloads) == 2
    assert fake.payloads[0]["model"] == fake.payloads[1]["model"]


def test_answer_moves_to_next_model_after_exhausted_retries(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "LLM_429_MAX_RETRIES", 1)
    monkeypatch.setattr(settings, "LLM_429_MAX_WAIT_SECONDS", 0.01)
    rate_limited = _FakeResponse(429, {"error": {"message": "rate limited"}})
    ok = _FakeResponse(200, {"choices": [{"message": {"content": "Hi."}}]})
    fake = _FakeClient([rate_limited, rate_limited, ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    assert llm_service.answer("Hello?") == "Hi."
    assert fake.payloads[0]["model"] == fake.payloads[1]["model"]
    assert fake.payloads[2]["model"] != fake.payloads[0]["model"]


def test_answer_falls_back_to_openai_after_groq_models_fail(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "openai-key")
    monkeypatch.setattr(settings, "OPENAI_FALLBACK_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_MODEL", "gpt-4o-mini")
    missing = [
        _FakeResponse(
            404,
            {"error": {"message": "model_not_found", "code": "model_not_found"}},
        )
        for _ in llm_service._models()
    ]
    ok = _FakeResponse(
        200, {"choices": [{"message": {"content": "OpenAI reply"}}]}
    )
    fake = _FakeClient([*missing, ok])
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    assert llm_service.answer("Question") == "OpenAI reply"
    assert fake.payloads[-1]["model"] == "gpt-4o-mini"


def test_openai_fallback_skipped_without_key(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    missing = [
        _FakeResponse(
            404,
            {"error": {"message": "model_not_found", "code": "model_not_found"}},
        )
        for _ in llm_service._models()
    ]
    fake = _FakeClient(missing)
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    assert llm_service.answer("Question") is None
    assert len(fake.payloads) == len(llm_service._models())


def test_openai_fallback_skipped_for_vision_calls(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "openai-key")
    monkeypatch.setattr(settings, "OPENAI_FALLBACK_ENABLED", True)
    missing = [
        _FakeResponse(
            404,
            {"error": {"message": "model_not_found", "code": "model_not_found"}},
        )
        for _ in llm_service._vision_models()
    ]
    fake = _FakeClient(missing)
    monkeypatch.setattr(llm_service.httpx, "Client", lambda timeout: fake)

    assert llm_service.answer_image(b"img", "image/png") is None
    assert len(fake.payloads) == len(llm_service._vision_models())
