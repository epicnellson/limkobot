"""Speech-to-text and text-to-speech with zero-cost fallbacks.

Transcription can also run a Krio (Sierra Leone) fine-tuned Whisper model so
Krio voice notes are understood, either locally through ``faster-whisper`` or
remotely through Hugging Face Inference Providers. Otherwise it uses Groq's free
Whisper endpoint when ``GROQ_API_KEY`` is set, then OpenAI as a secondary
provider, then a local ``faster-whisper`` model when installed (no API key).
Speech synthesis prefers the free Edge TTS service (no API key) and falls back
to OpenAI TTS.

Every helper degrades to None when no provider is usable or a request fails, so
the WhatsApp flow can still answer with text.
"""

import asyncio
import datetime
import io
import logging
import os
import tempfile
import threading
import time
import wave

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

TRANSCRIBE_TIMEOUT_SECONDS = 20
SPEECH_TIMEOUT_SECONDS = 20
EDGE_TTS_TIMEOUT_SECONDS = 15
MAX_TTS_CHARS = 700

_last_errors: dict[str, str] = {}
_whisper_model = None
_whisper_lock = threading.Lock()
_krio_model = None
_krio_model_lock = threading.Lock()
# Latch a failed load so a memory-starved host is not pushed into the same
# allocation on every voice note; a restart clears it.
_krio_model_failed = False
# Observability for the first-use load: a 248 MB download plus CTranslate2
# allocation is the slow part on a 512 MB host, so diagnostics expose whether
# the model ever loaded and how long the last warm/transcribe attempt took.
_started_at = datetime.datetime.now(datetime.timezone.utc)
_krio_warm_result: dict | None = None
_krio_last_result: dict | None = None
_last_transcribe_ms: int | None = None
_last_tts_ms: int | None = None
_last_tts_provider: str | None = None

# Krio is written with IPA-derived letters that English TTS voices skip or
# mangle ("Kushɛ", "fɔ", "dɛn"). Spell them the way an English voice reads them
# so the audio matches how the word sounds in Krio.
_TTS_SPELLING = {
    "ɛ": "eh",
    "Ɛ": "eh",
    "ɔ": "oh",
    "Ɔ": "oh",
    "ɖ": "d",
    "Ɖ": "d",
    "ɲ": "ny",
    "Ɲ": "ny",
    "ŋ": "ng",
    "Ŋ": "ng",
    "ʃ": "sh",
    "Ʃ": "sh",
    "ʒ": "zh",
    "Ʒ": "zh",
    "ɣ": "g",
    "Ɣ": "g",
    "ʋ": "v",
    "Ʋ": "v",
    "ɨ": "i",
    "Ɨ": "i",
}


def _speakable(text: str) -> str:
    """Rewrite Krio spelling so an English TTS voice pronounces it properly."""
    for source, spoken in _TTS_SPELLING.items():
        if source in text:
            text = text.replace(source, spoken)
    return text


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _silent_wav(seconds: float = 1.0, rate: int = 16000) -> bytes:
    """Minimal 16-bit mono silence used to exercise the model without audio."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * int(rate * seconds))
    return buffer.getvalue()


def _record_error(kind: str, message: str) -> None:
    _last_errors[kind] = message[:400]


def _rss_mb() -> int | None:
    """Resident set size in MiB, or None when the platform cannot report it.

    Exposed through diagnostics and the warm result so a memory-starved host
    can be observed before/after the model load instead of inferred from a
    silent restart.
    """
    try:
        with open("/proc/self/status", "r", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        pass
    try:
        import resource  # type: ignore[import-not-found]

        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) // 1024
    except Exception:  # noqa: BLE001 - telemetry is best-effort
        return None


class KrioModelInsufficientMemory(Exception):
    """The local Krio model cannot fit the container's memory limit."""


def _cgroup_memory_limit_mb() -> int | None:
    """Container memory ceiling in MiB from cgroup v2 or v1, or None.

    PaaS workers (Render included) cap memory through a cgroup, so this is the
    number the OOM killer enforces rather than the host's total RAM.
    """
    candidates = (
        "/sys/fs/cgroup/memory.max",
        "/sys/fs/cgroup/memory/memory.limit_in_bytes",
    )
    for path in candidates:
        try:
            with open(path, "r", encoding="ascii") as handle:
                raw = handle.read().strip()
        except OSError:
            continue
        if not raw or raw == "max":
            continue
        try:
            value = int(raw)
        except ValueError:
            continue
        # v1 reports a huge sentinel when unlimited; treat that as "no limit".
        if value <= 0 or value >= (1 << 40):
            continue
        return value // (1024 * 1024)
    return None


_krio_model_size_cache: dict[str, int | None] = {}


def _krio_model_size_mb(ref: str) -> int | None:
    """On-disk size of a local model path or HF repo's files, in MiB."""
    if ref in _krio_model_size_cache:
        return _krio_model_size_cache[ref]

    size: int | None = None
    if os.path.exists(ref):
        try:
            if os.path.isdir(ref):
                total = 0
                for root, _dirs, files in os.walk(ref):
                    for name in files:
                        total += os.path.getsize(os.path.join(root, name))
                size = total
            else:
                size = os.path.getsize(ref)
        except OSError:
            size = None
    else:
        try:
            from huggingface_hub import HfApi

            info = HfApi().model_info(ref, files_metadata=True)
            total = 0
            for sibling in info.siblings or []:
                if getattr(sibling, "size", None):
                    total += sibling.size
            size = total or None
        except Exception:  # noqa: BLE001 - size probe is best-effort
            size = None

    result = None if size is None else size // (1024 * 1024)
    _krio_model_size_cache[ref] = result
    return result


def _local_krio_fits(ref: str) -> bool:
    """Whether the local Krio model can load without exceeding the memory cap."""
    if not settings.KRIO_STT_MEMORY_GUARD:
        return True
    limit_mb = _cgroup_memory_limit_mb()
    if limit_mb is None:
        return True
    size_mb = _krio_model_size_mb(ref)
    if size_mb is None:
        # Unknown size: do not block the configured model on a failed probe.
        return True
    available_mb = limit_mb - (_rss_mb() or 0)
    return size_mb + settings.KRIO_STT_MEMORY_HEADROOM_MB <= available_mb


def _faster_whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def _local_stt_available() -> bool:
    return settings.LOCAL_STT_ENABLED and _faster_whisper_available()


def _krio_local_ref() -> str:
    """Local Krio model reference: an on-disk path or a CT2 repo id."""
    return settings.KRIO_STT_LOCAL_MODEL or settings.KRIO_STT_CT2_MODEL


def _krio_stt_source() -> str:
    """Return where the Krio model runs: 'local', 'huggingface', or ''."""
    if not settings.KRIO_STT_ENABLED:
        return ""
    if _krio_local_ref():
        return "local" if _faster_whisper_available() else ""
    if settings.HUGGINGFACE_API_KEY:
        return "huggingface"
    return ""


def _krio_stt_available() -> bool:
    return bool(_krio_stt_source())


def _stt_providers() -> list[str]:
    cloud = []
    if settings.GROQ_API_KEY:
        cloud.append("groq")
    if settings.OPENAI_API_KEY:
        cloud.append("openai")
    local = ["local"] if _local_stt_available() else []
    krio = ["krio"] if _krio_stt_available() else []
    # Krio first so a Krio voice note is not mis-transcribed as English.
    if krio and settings.KRIO_STT_FIRST:
        return krio + cloud + local
    return cloud + local + krio


def _tts_providers() -> list[str]:
    providers = []
    if settings.EDGE_TTS_ENABLED:
        providers.append("edge")
    if settings.OPENAI_API_KEY:
        providers.append("openai")
    return providers


def diagnostics() -> dict:
    return {
        "openai_key_configured": bool(settings.OPENAI_API_KEY),
        "groq_key_configured": bool(settings.GROQ_API_KEY),
        "stt_providers": _stt_providers(),
        "tts_providers": _tts_providers(),
        "stt_model": settings.STT_MODEL,
        "groq_stt_model": settings.GROQ_STT_MODEL,
        "local_stt_enabled": settings.LOCAL_STT_ENABLED,
        "local_stt_available": _local_stt_available(),
        "krio_stt_enabled": settings.KRIO_STT_ENABLED,
        "krio_stt_available": _krio_stt_available(),
        "krio_stt_source": _krio_stt_source(),
        "krio_stt_model": settings.KRIO_STT_MODEL,
        "krio_stt_local_model": settings.KRIO_STT_LOCAL_MODEL,
        "krio_stt_ct2_model": settings.KRIO_STT_CT2_MODEL,
        "krio_stt_local_ref": _krio_local_ref(),
        "krio_stt_model_failed": _krio_model_failed,
        "krio_model_loaded": _krio_model is not None,
        "krio_warm": dict(_krio_warm_result) if _krio_warm_result else None,
        "krio_last_transcribe": (
            dict(_krio_last_result) if _krio_last_result else None
        ),
        "process_started_at": _started_at.isoformat(),
        "rss_mb": _rss_mb(),
        "krio_stt_cpu_threads": settings.KRIO_STT_CPU_THREADS,
        "krio_stt_memory_guard": settings.KRIO_STT_MEMORY_GUARD,
        "krio_stt_memory_headroom_mb": settings.KRIO_STT_MEMORY_HEADROOM_MB,
        "cgroup_memory_limit_mb": _cgroup_memory_limit_mb(),
        "krio_stt_local_fits": (
            _local_krio_fits(_krio_local_ref()) if _krio_local_ref() else None
        ),
        "hf_key_configured": bool(settings.HUGGINGFACE_API_KEY),
        "whisper_model": settings.WHISPER_MODEL,
        "whisper_device": settings.WHISPER_DEVICE,
        "whisper_compute_type": settings.WHISPER_COMPUTE_TYPE,
        "tts_model": settings.TTS_MODEL,
        "tts_voice": settings.TTS_VOICE,
        "edge_tts_voice": settings.EDGE_TTS_VOICE,
        "edge_tts_rate": settings.EDGE_TTS_RATE,
        "last_transcribe_ms": _last_transcribe_ms,
        "last_tts_ms": _last_tts_ms,
        "last_tts_provider": _last_tts_provider,
        "voice_replies_enabled": settings.VOICE_REPLIES_ENABLED,
        "last_errors": dict(_last_errors),
    }


def startup_summary() -> dict:
    """Compact, secret-free wiring summary for the boot log."""
    return {
        "stt_providers": _stt_providers(),
        "stt_model": settings.STT_MODEL,
        "groq_stt_model": settings.GROQ_STT_MODEL,
        "local_stt_available": _local_stt_available(),
        "krio_stt_available": _krio_stt_available(),
        "krio_stt_source": _krio_stt_source(),
        "krio_stt_local_ref": _krio_local_ref(),
        "tts_providers": _tts_providers(),
        "voice_replies_enabled": settings.VOICE_REPLIES_ENABLED,
    }


def _transcribe_with(
    provider: str,
    base_url: str,
    api_key: str,
    model: str,
    audio_bytes: bytes,
    filename: str,
    content_type: str,
    extra_data: dict | None = None,
) -> str | None:
    url = f"{base_url}/audio/transcriptions"
    headers = {"Authorization": f"Bearer {api_key}"}
    files = {"file": (filename, audio_bytes, content_type)}
    data = {"model": model}
    if extra_data:
        data.update(extra_data)

    try:
        with httpx.Client(timeout=TRANSCRIBE_TIMEOUT_SECONDS) as client:
            response = client.post(url, headers=headers, files=files, data=data)
    except Exception as exc:  # noqa: BLE001 - voice is best-effort
        logger.exception("%s transcription request failed", provider)
        _record_error(f"transcribe:{provider}", f"{type(exc).__name__}: {exc}")
        return None

    if response.status_code >= 400:
        logger.warning(
            "%s transcription HTTP %s (model=%s): %s",
            provider,
            response.status_code,
            model,
            response.text[:400],
        )
        _record_error(
            f"transcribe:{provider}",
            f"HTTP {response.status_code}: {response.text[:200]}",
        )
        return None

    try:
        return (response.json().get("text") or "").strip() or None
    except Exception as exc:  # noqa: BLE001 - voice is best-effort
        logger.exception("%s transcription response was not JSON", provider)
        _record_error(f"transcribe:{provider}", f"{type(exc).__name__}: {exc}")
        return None


def _release_model(name: str) -> None:
    """Drop a cached model so the two Whisper weights are never resident together.

    This host has 512 MB; whisper-small int8 alone is ~250 MB on top of the
    interpreter, so swapping rather than stacking keeps headroom for audio decode.
    """
    global _whisper_model, _krio_model
    if name == "whisper" and _whisper_model is not None:
        _whisper_model = None
    elif name == "krio" and _krio_model is not None:
        _krio_model = None


def _get_whisper_model():
    global _whisper_model
    if _whisper_model is not None:
        return _whisper_model
    with _whisper_lock:
        if _whisper_model is None:
            _release_model("krio")
            from faster_whisper import WhisperModel

            _whisper_model = WhisperModel(
                settings.WHISPER_MODEL,
                device=settings.WHISPER_DEVICE,
                compute_type=settings.WHISPER_COMPUTE_TYPE,
            )
    return _whisper_model


def _get_krio_model():
    global _krio_model
    if _krio_model is not None:
        return _krio_model
    with _krio_model_lock:
        if _krio_model is None:
            ref = _krio_local_ref()
            if ref and not _local_krio_fits(ref):
                raise KrioModelInsufficientMemory(
                    f"{ref} needs ~{_krio_model_size_mb(ref)} MB plus "
                    f"{settings.KRIO_STT_MEMORY_HEADROOM_MB} MB headroom, over the "
                    f"{_cgroup_memory_limit_mb()} MB cap; skipping local model"
                )
            _release_model("whisper")
            from faster_whisper import WhisperModel

            _krio_model = WhisperModel(
                ref,
                device=settings.WHISPER_DEVICE,
                compute_type=settings.WHISPER_COMPUTE_TYPE,
                cpu_threads=max(1, settings.KRIO_STT_CPU_THREADS),
                num_workers=1,
            )
    return _krio_model


def _run_local_model(
    model,
    kind: str,
    audio_bytes: bytes,
    filename: str,
    language: str | None,
    initial_prompt: str | None = None,
) -> str | None:
    suffix = os.path.splitext(filename)[1] or ".ogg"
    path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            handle.write(audio_bytes)
            path = handle.name

        def _run(vad_filter: bool) -> str:
            kwargs = {
                "language": language,
                "vad_filter": vad_filter,
                "condition_on_previous_text": False,
            }
            if initial_prompt:
                kwargs["initial_prompt"] = initial_prompt
            segments, _info = model.transcribe(path, **kwargs)
            return " ".join(segment.text.strip() for segment in segments).strip()

        # A short, quiet clip such as a lone "hello" can be dropped entirely by
        # the voice-activity filter (it treats the speech as silence). Fall back
        # to a second pass without VAD so brief notes still get transcribed.
        text = _run(True) or _run(False)
        return text or None
    except Exception as exc:  # noqa: BLE001 - voice is best-effort
        logger.exception("%s Whisper transcription failed", kind)
        _record_error(kind, f"{type(exc).__name__}: {exc}")
        return None
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


def _transcribe_local(audio_bytes: bytes, filename: str) -> str | None:
    return _run_local_model(
        _get_whisper_model(),
        "transcribe:local",
        audio_bytes,
        filename,
        settings.WHISPER_LANGUAGE or None,
    )


def warm_krio() -> dict:
    """Load the local Krio model and run one silent decode.

    Returns timing and the observed outcome so an admin can tell whether the
    first-use download/load works on this host, without waiting on a real
    WhatsApp voice note.
    """
    global _krio_warm_result, _krio_model_failed
    ref = _krio_local_ref()
    if not ref:
        result = {"ok": False, "reason": "no_local_krio_model", "at": _now_iso()}
        _krio_warm_result = result
        return result
    if not _faster_whisper_available():
        result = {"ok": False, "reason": "faster_whisper_missing", "at": _now_iso()}
        _krio_warm_result = result
        return result

    started = time.monotonic()
    rss_before = _rss_mb()
    try:
        model = _get_krio_model()
    except KrioModelInsufficientMemory as exc:
        _krio_warm_result = {
            "ok": False,
            "ref": ref,
            "reason": "insufficient_memory",
            "error": str(exc),
            "rss_before_mb": rss_before,
            "at": _now_iso(),
        }
        return _krio_warm_result
    except Exception as exc:  # noqa: BLE001 - report instead of raising
        _krio_model_failed = True
        _record_error("warm:krio", f"{type(exc).__name__}: {exc}")
        _krio_warm_result = {
            "ok": False,
            "ref": ref,
            "stage": "load",
            "error": f"{type(exc).__name__}: {exc}",
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "rss_before_mb": rss_before,
            "rss_after_mb": _rss_mb(),
            "at": _now_iso(),
        }
        return _krio_warm_result

    load_ms = int((time.monotonic() - started) * 1000)
    rss_loaded = _rss_mb()
    decode_started = time.monotonic()
    text = _run_local_model(
        model,
        "warm:krio",
        _silent_wav(),
        "silence.wav",
        None,
        settings.KRIO_STT_PROMPT or None,
    )
    _krio_warm_result = {
        "ok": True,
        "ref": ref,
        "load_ms": load_ms,
        "decode_ms": int((time.monotonic() - decode_started) * 1000),
        "silence_chars": len(text or ""),
        "rss_before_mb": rss_before,
        "rss_after_mb": rss_loaded,
        "rss_peak_mb": _rss_mb(),
        "at": _now_iso(),
    }
    return _krio_warm_result


def _transcribe_krio_local(audio_bytes: bytes, filename: str) -> str | None:
    global _krio_model_failed, _krio_last_result
    if _krio_model_failed:
        return None
    started = time.monotonic()
    try:
        model = _get_krio_model()
    except KrioModelInsufficientMemory as exc:
        # Not latched: this is a sizing decision, not a broken model. Returning
        # None lets the provider loop fall through to the cloud STT providers.
        _record_error("transcribe:krio", f"memory_guard: {exc}")
        _krio_last_result = {
            "ok": False,
            "stage": "memory_guard",
            "error": str(exc),
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "at": _now_iso(),
        }
        return None
    except Exception as exc:  # noqa: BLE001 - voice is best-effort
        _krio_model_failed = True
        logger.exception("Krio Whisper model failed to load")
        _record_error("transcribe:krio", f"{type(exc).__name__}: {exc}")
        _krio_last_result = {
            "ok": False,
            "stage": "load",
            "error": f"{type(exc).__name__}: {exc}",
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "at": _now_iso(),
        }
        return None
    text = _run_local_model(
        model,
        "transcribe:krio",
        audio_bytes,
        filename,
        None,
        settings.KRIO_STT_PROMPT or None,
    )
    _krio_last_result = {
        "ok": True,
        "chars": len(text or ""),
        "empty": not text,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "at": _now_iso(),
    }
    return text


def _transcribe_krio(
    audio_bytes: bytes, filename: str, content_type: str
) -> str | None:
    if _krio_local_ref():
        return _transcribe_krio_local(audio_bytes, filename)
    if not settings.HUGGINGFACE_API_KEY:
        return None
    extra_data = {"prompt": settings.KRIO_STT_PROMPT} if settings.KRIO_STT_PROMPT else None
    return _transcribe_with(
        "krio",
        settings.HUGGINGFACE_STT_BASE_URL,
        settings.HUGGINGFACE_API_KEY,
        settings.KRIO_STT_MODEL,
        audio_bytes,
        filename,
        content_type,
        extra_data=extra_data,
    )


def transcribe(
    audio_bytes: bytes,
    filename: str = "voice.ogg",
    content_type: str = "audio/ogg",
) -> str | None:
    global _last_transcribe_ms

    if not audio_bytes:
        return None

    # Bias cloud Whisper toward Krio spelling; without this it writes Krio
    # speech as garbled English (e.g. "Kusho, Aldi body.").
    stt_prompt = settings.KRIO_STT_PROMPT or None
    cloud_extra = {"prompt": stt_prompt} if stt_prompt else None
    started = time.perf_counter()

    for provider in _stt_providers():
        if provider == "groq":
            text = _transcribe_with(
                "groq",
                settings.GROQ_BASE_URL,
                settings.GROQ_API_KEY,
                settings.GROQ_STT_MODEL,
                audio_bytes,
                filename,
                content_type,
                extra_data=cloud_extra,
            )
        elif provider == "openai":
            text = _transcribe_with(
                "openai",
                settings.OPENAI_BASE_URL,
                settings.OPENAI_API_KEY,
                settings.STT_MODEL,
                audio_bytes,
                filename,
                content_type,
                extra_data=cloud_extra,
            )
        elif provider == "local":
            text = _transcribe_local(audio_bytes, filename)
        else:
            text = _transcribe_krio(audio_bytes, filename, content_type)
        if text:
            _last_transcribe_ms = int((time.perf_counter() - started) * 1000)
            return text

    if not _stt_providers():
        _record_error(
            "transcribe",
            "No STT provider configured (set GROQ_API_KEY, HUGGINGFACE_API_KEY, "
            "or install faster-whisper)",
        )
    return None


def transcode_for_whatsapp(audio_bytes: bytes) -> bytes | None:
    """Re-encode captured/uploaded audio into the OGG/Opus WhatsApp accepts.

    Browsers record WebM or MP4, which Meta's Cloud API rejects as voice notes.
    PyAV (already bundled with faster-whisper) decodes any of them and encodes
    mono 48 kHz Opus in OGG, so the reply arrives as a real WhatsApp voice note.
    """
    if not audio_bytes:
        return None

    try:
        import av
    except ImportError:
        _record_error("transcode", "PyAV is not installed")
        return None

    output = io.BytesIO()
    try:
        with av.open(io.BytesIO(audio_bytes)) as source:
            audio_stream = next(
                (stream for stream in source.streams if stream.type == "audio"), None
            )
            if audio_stream is None:
                _record_error("transcode", "input has no audio stream")
                return None

            resampler = av.AudioResampler(format="s16", layout="mono", rate=48000)
            with av.open(output, mode="w", format="ogg") as target:
                target_stream = target.add_stream("libopus", rate=48000)
                target_stream.layout = "mono"

                for frame in source.decode(audio_stream):
                    frame.pts = None
                    for converted in resampler.resample(frame):
                        for packet in target_stream.encode(converted):
                            target.mux(packet)
                for packet in target_stream.encode(None):
                    target.mux(packet)
    except Exception as exc:  # noqa: BLE001 - voice is best-effort
        logger.exception("Voice-note transcode failed")
        _record_error("transcode", f"{type(exc).__name__}: {exc}")
        return None

    return output.getvalue() or None


def _synthesize_edge(text: str) -> bytes | None:
    try:
        import edge_tts
    except ImportError:
        _record_error("synthesize:edge", "edge-tts is not installed")
        return None

    async def _collect() -> bytes:
        communicate = edge_tts.Communicate(
            text, settings.EDGE_TTS_VOICE, rate=settings.EDGE_TTS_RATE
        )
        buffer = bytearray()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                buffer.extend(chunk["data"])
        return bytes(buffer)

    try:
        audio = asyncio.run(
            asyncio.wait_for(_collect(), timeout=EDGE_TTS_TIMEOUT_SECONDS)
        )
    except Exception as exc:  # noqa: BLE001 - voice is best-effort
        logger.exception("Edge TTS failed")
        _record_error("synthesize:edge", f"{type(exc).__name__}: {exc}")
        return None

    return audio or None


def _synthesize_openai(text: str) -> bytes | None:
    url = f"{settings.OPENAI_BASE_URL}/audio/speech"
    headers = {
        "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.TTS_MODEL,
        "voice": settings.TTS_VOICE,
        "input": text,
        "response_format": "mp3",
    }

    try:
        with httpx.Client(timeout=SPEECH_TIMEOUT_SECONDS) as client:
            response = client.post(url, headers=headers, json=payload)
    except Exception as exc:  # noqa: BLE001 - voice is best-effort
        logger.exception("OpenAI text-to-speech request failed")
        _record_error("synthesize:openai", f"{type(exc).__name__}: {exc}")
        return None

    if response.status_code >= 400:
        logger.warning(
            "OpenAI text-to-speech HTTP %s (model=%s): %s",
            response.status_code,
            settings.TTS_MODEL,
            response.text[:400],
        )
        _record_error(
            "synthesize:openai",
            f"HTTP {response.status_code}: {response.text[:200]}",
        )
        return None

    return response.content or None


def synthesize(text: str) -> bytes | None:
    global _last_tts_ms, _last_tts_provider

    text = (text or "").strip()
    if not text:
        return None

    text = _speakable(text[:MAX_TTS_CHARS])
    started = time.perf_counter()

    for provider in _tts_providers():
        if provider == "edge":
            audio = _synthesize_edge(text)
        else:
            audio = _synthesize_openai(text)
        if audio:
            _last_tts_ms = int((time.perf_counter() - started) * 1000)
            _last_tts_provider = provider
            return audio

    if not _tts_providers():
        _record_error("synthesize", "No TTS provider configured")
    return None
