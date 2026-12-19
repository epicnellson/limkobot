"""Helpers for keeping personally identifiable data out of application logs."""


def mask_phone(value: str | None) -> str:
    """Return a phone number safe to log (keeps a short, non-identifying hint)."""
    if not value:
        return "<none>"
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) <= 4:
        return "*" * len(digits)
    return f"{digits[:2]}***{digits[-2:]}"


def mask_email(value: str | None) -> str:
    """Return an email address safe to log (keeps only the domain)."""
    if not value:
        return "<none>"
    text = str(value).strip()
    if "@" not in text:
        return "***"
    local, domain = text.rsplit("@", 1)
    hint = local[:1] if local else ""
    return f"{hint}***@{domain}" if domain else "***"


def mask_identifier(value: str | None) -> str:
    """Mask an opaque identifier (IP, email, phone) while keeping a short hint."""
    if not value:
        return "<none>"
    text = str(value)
    if "@" in text:
        return mask_email(text)
    if len(text) <= 4:
        return "***"
    return f"{text[:2]}***{text[-2:]}"
