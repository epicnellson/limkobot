"""Best-effort client IP extraction for authentication rate limits.

Proxy chains append the address they saw on the right of ``X-Forwarded-For``.
The left-most entries are client supplied, so only the right-most non-empty
entry is trusted; without the header the socket peer is used.
"""

from fastapi import Request


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        entries = [part.strip() for part in forwarded.split(",") if part.strip()]
        if entries:
            return entries[-1][:64]
    if request.client is not None and request.client.host:
        return str(request.client.host)[:64]
    return "unknown"
