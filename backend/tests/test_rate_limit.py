from app.config import settings
from app.services import rate_limit
from app.services.rate_limit import SlidingWindowLimiter


def test_limiter_allows_up_to_limit_then_blocks():
    limiter = SlidingWindowLimiter(limit=3, window_seconds=60)

    assert [limiter.allow("user") for _ in range(3)] == [True, True, True]
    assert limiter.allow("user") is False


def test_limiter_tracks_senders_independently():
    limiter = SlidingWindowLimiter(limit=1, window_seconds=60)

    assert limiter.allow("a") is True
    assert limiter.allow("b") is True
    assert limiter.allow("a") is False


def test_limiter_reset_clears_state():
    limiter = SlidingWindowLimiter(limit=1, window_seconds=60)
    assert limiter.allow("user") is True
    assert limiter.allow("user") is False

    limiter.reset()

    assert limiter.allow("user") is True


def test_zero_limit_disables_limiter():
    limiter = SlidingWindowLimiter(limit=0, window_seconds=60)

    assert limiter.allow("user") is True
    assert limiter.allow("user") is True


def test_allow_inbound_respects_disabled_setting(monkeypatch):
    rate_limit.reset()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 1)

    assert rate_limit.allow_inbound("user") is True
    assert rate_limit.allow_inbound("user") is True


def test_allow_inbound_enforces_configured_limit(monkeypatch):
    rate_limit.reset()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_WINDOW_SECONDS", 60)

    assert rate_limit.allow_inbound("user") is True
    assert rate_limit.allow_inbound("user") is True
    assert rate_limit.allow_inbound("user") is False
