import sys
from types import SimpleNamespace

import pytest

from app.config import settings
from app.services import voice_service


def test_transcribe_returns_none_without_providers(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")

    assert voice_service.transcribe(b"fake-audio") is None


def test_transcribe_prefers_groq_over_openai(monkeypatch):
    calls = []

    def fake_transcribe(provider, *args, **kwargs):
        calls.append(provider)
        return "transcript"

    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "openai-key")
    monkeypatch.setattr(voice_service, "_transcribe_with", fake_transcribe)

    assert voice_service.transcribe(b"fake-audio") == "transcript"
    assert calls == ["groq"]


def test_transcribe_falls_back_to_openai(monkeypatch):
    calls = []

    def fake_transcribe(provider, *args, **kwargs):
        calls.append(provider)
        if provider == "groq":
            return None
        return "openai transcript"

    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "openai-key")
    monkeypatch.setattr(voice_service, "_transcribe_with", fake_transcribe)

    assert voice_service.transcribe(b"fake-audio") == "openai transcript"
    assert calls == ["groq", "openai"]


def test_transcribe_biases_cloud_whisper_with_krio_prompt(monkeypatch):
    captured = {}

    def fake_transcribe(provider, *args, **kwargs):
        captured["extra"] = kwargs.get("extra_data")
        return "transcript"

    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "KRIO_STT_PROMPT", "Kushɛ, aw di body?")
    monkeypatch.setattr(voice_service, "_transcribe_with", fake_transcribe)

    assert voice_service.transcribe(b"fake-audio") == "transcript"
    assert captured["extra"] == {"prompt": "Kushɛ, aw di body?"}


def test_transcribe_omits_prompt_when_krio_prompt_is_empty(monkeypatch):
    captured = {}

    def fake_transcribe(provider, *args, **kwargs):
        captured["extra"] = kwargs.get("extra_data")
        return "transcript"

    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "KRIO_STT_PROMPT", "")
    monkeypatch.setattr(voice_service, "_transcribe_with", fake_transcribe)

    assert voice_service.transcribe(b"fake-audio") == "transcript"
    assert captured["extra"] is None


def test_local_transcribe_retries_without_vad_for_short_clip(monkeypatch):
    calls = []

    class FakeModel:
        def transcribe(
            self, _path, language=None, vad_filter=True, condition_on_previous_text=False
        ):
            calls.append(vad_filter)
            if vad_filter:
                return [], None
            return [SimpleNamespace(text="hello")], None

    monkeypatch.setattr(voice_service, "_get_whisper_model", lambda: FakeModel())

    assert voice_service._transcribe_local(b"short-audio", "voice.ogg") == "hello"
    assert calls == [True, False]


def test_local_transcribe_returns_none_when_both_passes_empty(monkeypatch):
    calls = []

    class FakeModel:
        def transcribe(
            self, _path, language=None, vad_filter=True, condition_on_previous_text=False
        ):
            calls.append(vad_filter)
            return [], None

    monkeypatch.setattr(voice_service, "_get_whisper_model", lambda: FakeModel())

    assert voice_service._transcribe_local(b"silence", "voice.ogg") is None
    assert calls == [True, False]


def test_synthesize_returns_none_without_providers(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "EDGE_TTS_ENABLED", False)

    assert voice_service.synthesize("Hello") is None


def test_synthesize_returns_none_for_blank_text(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(settings, "EDGE_TTS_ENABLED", True)

    assert voice_service.synthesize("   ") is None


def test_synthesize_uses_edge_without_openai_key(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "EDGE_TTS_ENABLED", True)
    monkeypatch.setattr(voice_service, "_synthesize_edge", lambda _text: b"mp3")

    assert voice_service.synthesize("Hello") == b"mp3"


def test_synthesize_falls_back_to_openai(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "openai-key")
    monkeypatch.setattr(settings, "EDGE_TTS_ENABLED", True)
    monkeypatch.setattr(voice_service, "_synthesize_edge", lambda _text: None)
    monkeypatch.setattr(voice_service, "_synthesize_openai", lambda _text: b"openai-mp3")

    assert voice_service.synthesize("Hello") == b"openai-mp3"


def test_diagnostics_reports_provider_state(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "LOCAL_STT_ENABLED", False)

    report = voice_service.diagnostics()

    assert report["openai_key_configured"] is False
    assert report["groq_key_configured"] is True
    assert report["stt_providers"] == ["groq"]
    assert "edge" in report["tts_providers"]


def test_diagnostics_includes_local_stt_when_available(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    monkeypatch.setattr(voice_service, "_local_stt_available", lambda: True)

    report = voice_service.diagnostics()

    assert report["stt_providers"] == ["local"]
    assert report["local_stt_available"] is True


def _krio_settings(
    monkeypatch,
    *,
    hf_key="",
    local_model="",
    ct2_model="",
    first=True,
    enabled=True,
    memory_guard=False,
):
    monkeypatch.setattr(settings, "KRIO_STT_ENABLED", enabled)
    monkeypatch.setattr(settings, "KRIO_STT_LOCAL_MODEL", local_model)
    monkeypatch.setattr(settings, "KRIO_STT_CT2_MODEL", ct2_model)
    monkeypatch.setattr(settings, "KRIO_STT_FIRST", first)
    monkeypatch.setattr(settings, "HUGGINGFACE_API_KEY", hf_key)
    monkeypatch.setattr(settings, "KRIO_STT_MEMORY_GUARD", memory_guard)
    voice_service._krio_model_failed = False
    voice_service._krio_model_size_cache.clear()


def test_krio_provider_requires_key_or_local_model(monkeypatch):
    _krio_settings(monkeypatch, hf_key="", local_model="")

    assert voice_service._krio_stt_available() is False
    assert voice_service._krio_stt_source() == ""
    assert "krio" not in voice_service._stt_providers()


def test_krio_hf_provider_runs_first(monkeypatch):
    calls = []

    def fake_transcribe(provider, base_url, api_key, model, *args, **kwargs):
        calls.append((provider, base_url, api_key, model, kwargs.get("extra_data")))
        return "krio transcript"

    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    _krio_settings(monkeypatch, hf_key="hf-key", first=True)
    monkeypatch.setattr(voice_service, "_transcribe_with", fake_transcribe)

    assert voice_service.transcribe(b"fake-audio") == "krio transcript"
    assert [call[0] for call in calls] == ["krio"]
    assert calls[0][1] == settings.HUGGINGFACE_STT_BASE_URL
    assert calls[0][2] == "hf-key"
    assert calls[0][3] == settings.KRIO_STT_MODEL


def test_krio_provider_runs_after_cloud_when_not_first(monkeypatch):
    calls = []

    def fake_transcribe(provider, *args, **kwargs):
        calls.append(provider)
        return None if provider == "groq" else "krio transcript"

    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    _krio_settings(monkeypatch, hf_key="hf-key", first=False)
    monkeypatch.setattr(voice_service, "_transcribe_with", fake_transcribe)

    assert voice_service.transcribe(b"fake-audio") == "krio transcript"
    assert calls == ["groq", "krio"]


def test_krio_local_model_takes_precedence_over_hf(monkeypatch):
    calls = []

    monkeypatch.setattr(voice_service, "_faster_whisper_available", lambda: True)
    monkeypatch.setattr(
        voice_service,
        "_transcribe_krio_local",
        lambda audio, name: calls.append("local") or "local krio",
    )
    _krio_settings(monkeypatch, hf_key="hf-key", local_model="/models/krio")

    assert voice_service._krio_stt_source() == "local"
    assert voice_service._transcribe_krio(b"a", "voice.ogg", "audio/ogg") == "local krio"
    assert calls == ["local"]


def test_krio_ct2_repo_enables_local_without_key(monkeypatch):
    monkeypatch.setattr(voice_service, "_faster_whisper_available", lambda: True)
    _krio_settings(monkeypatch, hf_key="", ct2_model="epicnellson/krio-ct2")

    assert voice_service._krio_local_ref() == "epicnellson/krio-ct2"
    assert voice_service._krio_stt_source() == "local"
    assert voice_service._krio_stt_available() is True
    assert voice_service._stt_providers()[0] == "krio"


def test_krio_local_path_wins_over_ct2_repo(monkeypatch):
    monkeypatch.setattr(voice_service, "_faster_whisper_available", lambda: True)
    _krio_settings(
        monkeypatch,
        local_model="/models/krio",
        ct2_model="epicnellson/krio-ct2",
    )

    assert voice_service._krio_local_ref() == "/models/krio"


def test_krio_ct2_repo_ignored_without_faster_whisper(monkeypatch):
    monkeypatch.setattr(voice_service, "_faster_whisper_available", lambda: False)
    _krio_settings(monkeypatch, hf_key="", ct2_model="epicnellson/krio-ct2")

    assert voice_service._krio_stt_available() is False
    assert "krio" not in voice_service._stt_providers()


def test_diagnostics_reports_krio_local_ref(monkeypatch):
    monkeypatch.setattr(voice_service, "_faster_whisper_available", lambda: True)
    _krio_settings(monkeypatch, ct2_model="epicnellson/krio-ct2")

    report = voice_service.diagnostics()

    assert report["krio_stt_ct2_model"] == "epicnellson/krio-ct2"
    assert report["krio_stt_local_ref"] == "epicnellson/krio-ct2"
    assert report["krio_stt_source"] == "local"


def test_krio_disabled_skips_provider(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    _krio_settings(monkeypatch, hf_key="hf-key", enabled=False)

    assert "krio" not in voice_service._stt_providers()
    assert voice_service._krio_stt_available() is False


def _install_fake_faster_whisper(monkeypatch):
    loads = []

    class FakeWhisperModel:
        def __init__(self, name, device=None, compute_type=None, **kwargs):
            loads.append(name)

        def transcribe(self, path, **kwargs):
            return [], None

    module = SimpleNamespace(WhisperModel=FakeWhisperModel)
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    return loads


def test_loading_krio_releases_english_model(monkeypatch):
    loads = _install_fake_faster_whisper(monkeypatch)
    monkeypatch.setattr(voice_service, "_whisper_model", None)
    monkeypatch.setattr(voice_service, "_krio_model", None)
    _krio_settings(monkeypatch, ct2_model="epicnellson/krio-ct2")

    voice_service._get_whisper_model()
    assert loads == ["tiny"]

    voice_service._get_krio_model()

    assert loads == ["tiny", "epicnellson/krio-ct2"]
    assert voice_service._whisper_model is None
    assert voice_service._krio_model is not None


def test_loading_english_releases_krio_model(monkeypatch):
    loads = _install_fake_faster_whisper(monkeypatch)
    monkeypatch.setattr(voice_service, "_whisper_model", None)
    monkeypatch.setattr(voice_service, "_krio_model", None)
    _krio_settings(monkeypatch, ct2_model="epicnellson/krio-ct2")

    voice_service._get_krio_model()
    voice_service._get_whisper_model()

    assert loads == ["epicnellson/krio-ct2", "tiny"]
    assert voice_service._krio_model is None
    assert voice_service._whisper_model is not None


def test_krio_model_load_failure_is_not_retried(monkeypatch):
    calls = []

    def boom():
        calls.append("load")
        raise MemoryError("not enough memory")

    monkeypatch.setattr(voice_service, "_get_krio_model", boom)
    _krio_settings(monkeypatch, ct2_model="epicnellson/krio-ct2")

    assert voice_service._transcribe_krio_local(b"a", "voice.ogg") is None
    assert voice_service._transcribe_krio_local(b"b", "voice.ogg") is None
    assert calls == ["load"]
    assert voice_service.diagnostics()["krio_stt_model_failed"] is True
    voice_service._krio_model_failed = False


def test_warm_krio_loads_and_decodes_silence(monkeypatch):
    loads = _install_fake_faster_whisper(monkeypatch)
    monkeypatch.setattr(voice_service, "_krio_model", None)
    monkeypatch.setattr(voice_service, "_krio_warm_result", None)
    _krio_settings(monkeypatch, ct2_model="epicnellson/krio-ct2")

    result = voice_service.warm_krio()

    assert result["ok"] is True
    assert result["ref"] == "epicnellson/krio-ct2"
    assert result["silence_chars"] == 0
    assert result["load_ms"] >= 0
    assert "rss_before_mb" in result and "rss_peak_mb" in result
    assert loads == ["epicnellson/krio-ct2"]
    assert voice_service.diagnostics()["krio_model_loaded"] is True
    assert "rss_mb" in voice_service.diagnostics()
    voice_service._krio_model = None


def test_warm_krio_reports_load_failure(monkeypatch):
    def boom():
        raise MemoryError("not enough memory")

    monkeypatch.setattr(voice_service, "_get_krio_model", boom)
    monkeypatch.setattr(voice_service, "_krio_warm_result", None)
    _krio_settings(monkeypatch, ct2_model="epicnellson/krio-ct2")

    result = voice_service.warm_krio()

    assert result["ok"] is False
    assert result["stage"] == "load"
    assert "MemoryError" in result["error"]
    assert voice_service._krio_model_failed is True
    voice_service._krio_model_failed = False


def test_warm_krio_without_local_model_is_noop(monkeypatch):
    _krio_settings(monkeypatch, hf_key="hf-key")
    monkeypatch.setattr(voice_service, "_krio_warm_result", None)

    result = voice_service.warm_krio()

    assert result["ok"] is False
    assert result["reason"] == "no_local_krio_model"


def test_diagnostics_reports_warm_and_boot_fields(monkeypatch):
    _krio_settings(monkeypatch, ct2_model="epicnellson/krio-ct2")
    monkeypatch.setattr(voice_service, "_krio_warm_result", None)
    monkeypatch.setattr(voice_service, "_krio_last_result", None)

    report = voice_service.diagnostics()

    assert report["krio_warm"] is None
    assert report["krio_last_transcribe"] is None
    assert report["krio_model_loaded"] is False
    assert report["process_started_at"]


def _force_tight_memory(monkeypatch, *, limit_mb=512, size_mb=248, rss_mb=146):
    monkeypatch.setattr(voice_service, "_cgroup_memory_limit_mb", lambda: limit_mb)
    monkeypatch.setattr(voice_service, "_krio_model_size_mb", lambda ref: size_mb)
    monkeypatch.setattr(voice_service, "_rss_mb", lambda: rss_mb)


def test_local_krio_fits_true_when_limit_unknown(monkeypatch):
    monkeypatch.setattr(voice_service, "_cgroup_memory_limit_mb", lambda: None)
    monkeypatch.setattr(settings, "KRIO_STT_MEMORY_GUARD", True)

    assert voice_service._local_krio_fits("epicnellson/krio-ct2") is True


def test_local_krio_does_not_fit_oversized_model(monkeypatch):
    monkeypatch.setattr(settings, "KRIO_STT_MEMORY_GUARD", True)
    monkeypatch.setattr(settings, "KRIO_STT_MEMORY_HEADROOM_MB", 160)
    _force_tight_memory(monkeypatch)

    assert voice_service._local_krio_fits("epicnellson/krio-ct2") is False


def test_memory_guard_skips_model_without_latching(monkeypatch):
    _install_fake_faster_whisper(monkeypatch)
    monkeypatch.setattr(voice_service, "_krio_model", None)
    monkeypatch.setattr(settings, "KRIO_STT_MEMORY_HEADROOM_MB", 160)
    _force_tight_memory(monkeypatch)
    _krio_settings(monkeypatch, ct2_model="epicnellson/krio-ct2", memory_guard=True)

    with pytest.raises(voice_service.KrioModelInsufficientMemory):
        voice_service._get_krio_model()
    assert voice_service._krio_model is None

    assert voice_service._transcribe_krio_local(b"a", "voice.ogg") is None
    assert voice_service._krio_model_failed is False
    assert voice_service._krio_last_result["stage"] == "memory_guard"


def test_krio_falls_through_to_groq_when_local_too_big(monkeypatch):
    _install_fake_faster_whisper(monkeypatch)
    monkeypatch.setattr(voice_service, "_krio_model", None)
    monkeypatch.setattr(settings, "KRIO_STT_MEMORY_HEADROOM_MB", 160)
    _force_tight_memory(monkeypatch)
    monkeypatch.setattr(settings, "GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    _krio_settings(monkeypatch, ct2_model="epicnellson/krio-ct2", memory_guard=True)

    def fake_transcribe(provider, *args, **kwargs):
        return "groq krio transcript" if provider == "groq" else None

    monkeypatch.setattr(voice_service, "_transcribe_with", fake_transcribe)

    assert voice_service._stt_providers()[:2] == ["krio", "groq"]
    assert voice_service.transcribe(b"fake-audio") == "groq krio transcript"
    assert voice_service._krio_model_failed is False


def test_warm_krio_reports_insufficient_memory(monkeypatch):
    _install_fake_faster_whisper(monkeypatch)
    monkeypatch.setattr(voice_service, "_krio_model", None)
    monkeypatch.setattr(voice_service, "_krio_warm_result", None)
    monkeypatch.setattr(settings, "KRIO_STT_MEMORY_HEADROOM_MB", 160)
    _force_tight_memory(monkeypatch)
    _krio_settings(monkeypatch, ct2_model="epicnellson/krio-ct2", memory_guard=True)

    result = voice_service.warm_krio()

    assert result["ok"] is False
    assert result["reason"] == "insufficient_memory"
    assert voice_service._krio_model_failed is False


def test_speakable_spells_krio_letters_for_english_tts():
    spoken = voice_service._speakable("Kushɛ, aw di body? A de fine, fɔ ɔn program, dɛn.")

    assert "Kusheh" in spoken
    assert "foh" in spoken
    assert "ohn" in spoken
    assert "dehn" in spoken
    for letter in "ɛɔɖɲŋʃʒɣʋɨ":
        assert letter not in spoken


def test_synthesize_normalizes_krio_text_before_tts(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "EDGE_TTS_ENABLED", True)
    seen = []
    monkeypatch.setattr(
        voice_service,
        "_synthesize_edge",
        lambda text: (seen.append(text), b"mp3")[1],
    )

    assert voice_service.synthesize("Kushɛ, fɔ di program") == b"mp3"
    assert seen == ["Kusheh, foh di program"]
