"""Best-effort client IP extraction for authentication rate limits.

Each proxy in the chain appends the address it saw to the right of
``X-Forwarded-For``; left-most entries are client supplied. With
``TRUSTED_PROXY_COUNT`` (default 1, matching Render's single proxy) the Nth
entry from the right is trusted. A count of 0 ignores the header and uses the
socket peer; a header with fewer entries than the count falls back to its
left-most entry.
"""

from fastapi import Request

from app.config import settings


def _socket_peer(request: Request) -> str:
    if request.client is not None and request.client.host:
        return str(request.client.host)[:64]
    return "unknown"


def client_ip(request: Request) -> str:
    trusted = int(settings.TRUSTED_PROXY_COUNT)
    if trusted > 0:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            entries = [part.strip() for part in forwarded.split(",") if part.strip()]
            if entries:
                index = max(0, len(entries) - trusted)
                return entries[index][:64]
    return _socket_peer(request)
