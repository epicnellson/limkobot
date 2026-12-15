"""Helpers for keeping personally identifiable data out of application logs."""


def mask_phone(value: str | None) -> str:
    """Return a phone number safe to log (keeps a short, non-identifying hint)."""
    if not value:
        return "<none>"
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) <= 4:
        return "*" * len(digits)
    return f"{digits[:2]}***{digits[-2:]}"
