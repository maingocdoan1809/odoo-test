"""Limit and redact text included in user-visible events and responses."""
import re

_SECRET = re.compile(r"(?i)(\b(?:token|password|api[_ -]?key|authorization)\b[\"']?\s*[:=]\s*|\bBearer\s+)[^\s,;\"']+")


def visible_text(text: str) -> str:
    return _SECRET.sub(r"\1[redacted]", text)[:32_000]


def visible_payload(value):
    if isinstance(value, dict):
        return {key: visible_payload(item) for key, item in value.items()}
    if isinstance(value, list):
        return [visible_payload(item) for item in value]
    return visible_text(value) if isinstance(value, str) else value
