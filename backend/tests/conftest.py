import os

# Keep the unit-test suite fully offline and deterministic. The app reads
# DATABASE_URL when app.config is first imported, so this must happen before any
# ``app.*`` import below. With no database the reply pipeline uses its in-memory
# fallbacks instead of trying (and slowly timing out against) the live pooler.
os.environ["DATABASE_URL"] = ""

import pytest  # noqa: E402

from app.config import settings  # noqa: E402
from app.routers import auth  # noqa: E402
from app.services import dedupe, media_service, rate_limit, state_store  # noqa: E402


@pytest.fixture(autouse=True)
def offline_whatsapp(monkeypatch):
    """Keep the test suite off external services and independent of local secrets."""
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "EMBEDDINGS_API_KEY", "")
    monkeypatch.setattr(settings, "SUPABASE_URL", "")
    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "")
    media_service.reset_client()
    monkeypatch.delenv("WHATSAPP_APP_SECRET", raising=False)
    # No access token means the best-effort Graph API helpers (typing indicator,
    # outbound sends) short-circuit instead of hitting the network, even if a
    # real token exists in the developer's environment.
    monkeypatch.delenv("WHATSAPP_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(auth, "send_message", lambda *args, **kwargs: None)
    dedupe.reset_dedupe()
    rate_limit.reset()
    state_store.reset_local()
    yield
    dedupe.reset_dedupe()
    rate_limit.reset()
    state_store.reset_local()
