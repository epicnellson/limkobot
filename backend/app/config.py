import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

JWT_SECRET_MIN_LENGTH = 32

load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")


def _database_url() -> str:
    """Normalize a plain Postgres URL onto the installed psycopg (v3) driver."""
    url = os.getenv("DATABASE_URL", "").strip()
    for prefix in ("postgres://", "postgresql://", "postgresql+psycopg2://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


class Settings:
    APP_NAME = "LimkoBot API"
    APP_VERSION = "0.2.16"
    DEBUG = os.getenv("DEBUG", "false").lower() == "true"
    # "production" enables stricter startup checks (real JWT secret, Meta app
    # secret). Defaults to development so local runs and tests are unchanged.
    ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()

    # Optional comma-separated browser origins for the dashboard. When unset the
    # API keeps a permissive (credential-less) CORS policy for public clients.
    CORS_ORIGINS = os.getenv("CORS_ORIGINS", "").strip()

    SUPABASE_URL = os.getenv("SUPABASE_URL", "")
    SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", os.getenv("SUPABASE_KEY", ""))
    SUPABASE_KEY = SUPABASE_ANON_KEY
    SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")

    DATABASE_URL = _database_url()
    # Keep pool_size + max_overflow below the pooler's client limit. Supabase's
    # transaction pooler (port 6543) defaults to a small per-project cap, and
    # several Render instances share it, so 5 + 5 per instance is safer than the
    # old 10 + 10. Override per deployment if the plan allows more.
    DB_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "5"))
    DB_MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "5"))
    DB_POOL_TIMEOUT_SECONDS = int(os.getenv("DB_POOL_TIMEOUT_SECONDS", "20"))
    DB_POOL_RECYCLE_SECONDS = int(os.getenv("DB_POOL_RECYCLE_SECONDS", "1800"))
    DB_CONNECT_TIMEOUT_SECONDS = int(os.getenv("DB_CONNECT_TIMEOUT_SECONDS", "5"))
    # Server-side ceiling for every statement on a pooled connection. A cold or
    # overloaded pooler otherwise lets a single query hang for 10s+ while the
    # RAG timeout abandons the thread and leaks a checked-out connection.
    DB_STATEMENT_TIMEOUT_MS = int(os.getenv("DB_STATEMENT_TIMEOUT_MS", "5000"))
    # Kill a session that checked out a connection and then stalled mid
    # transaction, so the pooler cannot accumulate idle-in-transaction slots.
    DB_IDLE_TX_TIMEOUT_MS = int(os.getenv("DB_IDLE_TX_TIMEOUT_MS", "15000"))
    # TCP keepalives keep NAT/pooler idle sessions from silently dying, which
    # turns the next query into a 4-27s reconnect.
    DB_KEEPALIVE_IDLE_SECONDS = int(os.getenv("DB_KEEPALIVE_IDLE_SECONDS", "30"))
    DB_KEEPALIVE_INTERVAL_SECONDS = int(
        os.getenv("DB_KEEPALIVE_INTERVAL_SECONDS", "10")
    )
    DB_KEEPALIVE_COUNT = int(os.getenv("DB_KEEPALIVE_COUNT", "5"))
    DB_APPLICATION_NAME = os.getenv("DB_APPLICATION_NAME", "limkobot")
    # Open this many connections during startup so the first WhatsApp message
    # does not pay the full TLS + pooler handshake. Keep it small.
    DB_POOL_PREWARM_CONNECTIONS = int(os.getenv("DB_POOL_PREWARM_CONNECTIONS", "2"))

    # Durable conversation state. A sender's session is reset after this many
    # hours of inactivity. Set to 0 to disable expiry.
    SESSION_TTL_HOURS = float(os.getenv("SESSION_TTL_HOURS", "24"))

    # Generic Postgres-backed cache used for cross-instance lookups.
    CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "300"))
    CACHE_MAX_ENTRIES = int(os.getenv("CACHE_MAX_ENTRIES", "512"))

    # Durable webhook queue worker (one daemon thread per process).
    JOB_WORKER_ENABLED = os.getenv("JOB_WORKER_ENABLED", "true").lower() == "true"
    JOB_WORKER_POLL_SECONDS = float(os.getenv("JOB_WORKER_POLL_SECONDS", "1"))

    # Best-effort inbound flood protection for the WhatsApp webhook.
    RATE_LIMIT_ENABLED = os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true"
    RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "20"))
    RATE_LIMIT_WINDOW_SECONDS = float(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))

    # Number of reverse proxies in front of the API that append to
    # X-Forwarded-For (Render = 1). Raise to 2 when another proxy such as
    # Cloudflare sits in front; 0 ignores the header and uses the socket peer.
    TRUSTED_PROXY_COUNT = int(os.getenv("TRUSTED_PROXY_COUNT", "1"))

    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
    OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-ada-002")
    LLM_MODEL = os.getenv("LLM_MODEL", "gpt-3.5-turbo")
    STT_MODEL = os.getenv("STT_MODEL", "whisper-1")
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
    GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
    GROQ_STT_MODEL = os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo")
    GROQ_LLM_MODEL = os.getenv("GROQ_LLM_MODEL", "openai/gpt-oss-20b")
    GROQ_VISION_MODEL = os.getenv(
        "GROQ_VISION_MODEL", "qwen/qwen3.8-27b"
    )
    # Optional second provider: when every Groq model fails (rate limit, outage)
    # a configured OpenAI key gets one attempt with LLM_MODEL. Off without a key.
    OPENAI_FALLBACK_ENABLED = (
        os.getenv("OPENAI_FALLBACK_ENABLED", "true").lower() == "true"
    )
    LLM_429_MAX_RETRIES = int(os.getenv("LLM_429_MAX_RETRIES", "1"))
    LLM_429_MAX_WAIT_SECONDS = float(os.getenv("LLM_429_MAX_WAIT_SECONDS", "2"))
    # Optional JSON intent/entity router. Off by default: it adds one Groq call
    # per unmatched message, so enable only when odd phrasing matters more.
    LLM_ROUTER_ENABLED = os.getenv("LLM_ROUTER_ENABLED", "false").lower() == "true"
    LLM_ROUTER_TIMEOUT_SECONDS = float(os.getenv("LLM_ROUTER_TIMEOUT_SECONDS", "8"))
    EDGE_TTS_ENABLED = os.getenv("EDGE_TTS_ENABLED", "true").lower() == "true"
    EDGE_TTS_VOICE = os.getenv("EDGE_TTS_VOICE", "en-NG-AbeoNeural")
    EDGE_TTS_RATE = os.getenv("EDGE_TTS_RATE", "+10%")
    # Local, key-free speech-to-text (faster-whisper). Used when no cloud key is set.
    LOCAL_STT_ENABLED = os.getenv("LOCAL_STT_ENABLED", "true").lower() == "true"
    WHISPER_MODEL = os.getenv("WHISPER_MODEL", "tiny")
    WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cpu")
    WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
    WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "en")
    TTS_MODEL = os.getenv("TTS_MODEL", "gpt-4o-mini-tts")
    TTS_VOICE = os.getenv("TTS_VOICE", "alloy")
    VOICE_REPLIES_ENABLED = os.getenv("VOICE_REPLIES_ENABLED", "true").lower() == "true"

    # Krio-aware speech-to-text (Sierra Leone Krio Whisper fine-tune).
    # Disabled by default wiring: it only activates when HUGGINGFACE_API_KEY,
    # KRIO_STT_LOCAL_MODEL, or KRIO_STT_CT2_MODEL is set, so English-only
    # deployments are unchanged.
    KRIO_STT_ENABLED = os.getenv("KRIO_STT_ENABLED", "true").lower() == "true"
    KRIO_STT_MODEL = os.getenv("KRIO_STT_MODEL", "MosesJoshuaCoker/best_for_now")
    KRIO_STT_LOCAL_MODEL = os.getenv("KRIO_STT_LOCAL_MODEL", "")
    # CTranslate2 (faster-whisper) model, local path or Hugging Face repo id.
    # Leave empty to download the original transformers model via the HF API.
    KRIO_STT_CT2_MODEL = os.getenv("KRIO_STT_CT2_MODEL", "")
    KRIO_STT_FIRST = os.getenv("KRIO_STT_FIRST", "true").lower() == "true"
    # Decoder prompt that biases Whisper toward Sierra Leone Krio spelling.
    # Sent to the local model and the cloud providers (Groq/OpenAI) so Krio
    # speech is written as Krio instead of garbled English. Kept short: Whisper
    # only conditions style/vocabulary on it and ignores roughly the last 224
    # tokens. Set to an empty string to disable the bias entirely.
    KRIO_STT_PROMPT = os.getenv(
        "KRIO_STT_PROMPT",
        "Sierra Leone Krio and English. Kushɛ, aw di body? A de fine, tenki. "
        "Aw yu de? A want fɔ ask bɔt Limkokwing fees, program, exam ɔ registration.",
    )
    # CPU threads for the local Krio model. Keep low on a 512 MB host: fewer
    # threads means lower peak memory during load and decode.
    KRIO_STT_CPU_THREADS = int(os.getenv("KRIO_STT_CPU_THREADS", "1"))
    # Refuse to load the local Krio model when the container's cgroup limit
    # cannot hold it plus headroom, so a too-large model falls through to the
    # cloud STT providers instead of OOM-killing the worker.
    KRIO_STT_MEMORY_GUARD = os.getenv("KRIO_STT_MEMORY_GUARD", "true").lower() == "true"
    KRIO_STT_MEMORY_HEADROOM_MB = int(os.getenv("KRIO_STT_MEMORY_HEADROOM_MB", "160"))
    HUGGINGFACE_API_KEY = os.getenv("HUGGINGFACE_API_KEY", "")
    HUGGINGFACE_STT_BASE_URL = os.getenv(
        "HUGGINGFACE_STT_BASE_URL", "https://router.huggingface.co/v1"
    )

    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "change-me-in-production")
    JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

    # Seeded admin account for the dashboard (created on startup when a DB exists)
    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
    ADMIN_PHONE = os.getenv("ADMIN_PHONE", "+23225000000")
    ADMIN_NAME = os.getenv("ADMIN_NAME", "LimkoBot Administrator")

    EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
    EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
    EMAIL_USER = os.getenv("EMAIL_USER", "")
    EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "")
    # Comma-separated staff addresses notified of a new WhatsApp support request.
    # Falls back to ADMIN_EMAIL when unset.
    SUPPORT_NOTIFY_EMAILS = os.getenv("SUPPORT_NOTIFY_EMAILS", "")
    # Optional approved WhatsApp template used to alert ADMIN_PHONE when the
    # free-form text cannot be delivered (for example outside the 24h window).
    SUPPORT_NOTIFY_TEMPLATE_NAME = os.getenv("SUPPORT_NOTIFY_TEMPLATE_NAME", "")
    SUPPORT_NOTIFY_TEMPLATE_LANG = os.getenv("SUPPORT_NOTIFY_TEMPLATE_LANG", "en_US")
    # Hours without staff activity before an assigned support chat returns to
    # the bot. Set to 0 to disable auto-release.
    SUPPORT_AUTO_RELEASE_HOURS = float(
        os.getenv("SUPPORT_AUTO_RELEASE_HOURS", "24") or "24"
    )
    # Vision calls need more time than text replies to send an image and read it.
    VISION_TIMEOUT_SECONDS = float(os.getenv("VISION_TIMEOUT_SECONDS", "40"))
    VISION_REQUEST_TIMEOUT_SECONDS = float(os.getenv("VISION_REQUEST_TIMEOUT_SECONDS", "20"))

    FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
    BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

    # RAG (Track A: hybrid keyword retrieval on Postgres; no paid services)
    RAG_ENABLED = os.getenv("RAG_ENABLED", "true").lower() == "true"
    RAG_TOP_K = int(os.getenv("RAG_TOP_K", "4"))
    RAG_MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.15"))
    RAG_TIMEOUT_SECONDS = float(os.getenv("RAG_TIMEOUT_SECONDS", "12"))
    RAG_MAX_CONCURRENCY = int(os.getenv("RAG_MAX_CONCURRENCY", "8"))
    RAG_CACHE_TTL_SECONDS = int(os.getenv("RAG_CACHE_TTL_SECONDS", "120"))
    RAG_CACHE_MAX_ENTRIES = int(os.getenv("RAG_CACHE_MAX_ENTRIES", "128"))

    # Private media storage (Supabase Storage). The bucket must be private; the
    # service-role key is used only server-side to upload and sign downloads.
    SUPABASE_STORAGE_BUCKET = os.getenv("SUPABASE_STORAGE_BUCKET", "limkobot-media")
    # How many attachments one reply may carry. Hard-capped at 3.
    MEDIA_MAX_ATTACHMENTS = max(
        1, min(3, int(os.getenv("MEDIA_MAX_ATTACHMENTS", "1")))
    )
    # A retrieved document is attached only when its best chunk scores at least
    # this. Defaults to the RAG threshold so attached files match the answer.
    MEDIA_ATTACH_MIN_SCORE = float(
        os.getenv("MEDIA_ATTACH_MIN_SCORE", str(RAG_MIN_SCORE))
    )
    # Meta media IDs expire after ~30 days; refresh ours a few days early.
    MEDIA_ID_MAX_AGE_DAYS = int(os.getenv("MEDIA_ID_MAX_AGE_DAYS", "25"))
    MEDIA_MAX_IMAGE_BYTES = int(
        os.getenv("MEDIA_MAX_IMAGE_BYTES", str(5 * 1024 * 1024))
    )
    MEDIA_MAX_PDF_BYTES = int(
        os.getenv("MEDIA_MAX_PDF_BYTES", str(16 * 1024 * 1024))
    )

    # Sentiment scoring: messages at or below this score are flagged for staff.
    SENTIMENT_DISTRESS_THRESHOLD = float(
        os.getenv("SENTIMENT_DISTRESS_THRESHOLD", "-0.5")
    )

    # RAG (Track B: optional embedding provider, disabled by default)
    RAG_EMBEDDINGS_ENABLED = os.getenv("RAG_EMBEDDINGS_ENABLED", "false").lower() == "true"
    EMBEDDINGS_API_KEY = os.getenv("EMBEDDINGS_API_KEY", "")
    EMBEDDINGS_BASE_URL = os.getenv("EMBEDDINGS_BASE_URL", "")
    EMBEDDINGS_MODEL = os.getenv("EMBEDDINGS_MODEL", "")
    EMBEDDINGS_DIMENSIONS = int(os.getenv("EMBEDDINGS_DIMENSIONS", "384"))

    def cors_origins(self) -> list[str]:
        """Explicit allowed browser origins, or [] to keep the open policy.

        Bearer-token auth never relies on cookies, so the open policy disables
        credentials and remains safe for a public API; set CORS_ORIGINS to lock
        the dashboard down to known origins.
        """
        return [
            origin.strip()
            for origin in (self.CORS_ORIGINS or "").split(",")
            if origin.strip()
        ]


settings = Settings()
