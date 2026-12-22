"""Guardrails: PII redaction, blocked-topic enforcement, and JSON repair."""

import json
import re
from typing import Any

_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_RE = re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")
_PHONE_RE = re.compile(r"\b(?:\+?\d{1,3}[-\s]?)?(?:\(\d{3}\)|\d{3})[-\s]\d{3}[-\s]\d{4}\b")
_API_KEY_RE = re.compile(r"\b(?:sk|tmt)_[A-Za-z0-9_-]{12,}\b")
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def redact_pii(text: str) -> str:
    """Redact common PII and secret patterns from text."""
    out = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    out = _SSN_RE.sub("[REDACTED_SSN]", out)
    out = _CARD_RE.sub("[REDACTED_CARD]", out)
    out = _PHONE_RE.sub("[REDACTED_PHONE]", out)
    out = _API_KEY_RE.sub("[REDACTED_API_KEY]", out)
    return out


def check_blocked_topics(text: str, blocked_topics: list[str]) -> str | None:
    """Return the first blocked topic found in text (case-insensitive), or None."""
    if not blocked_topics or not text:
        return None
    lowered = text.lower()
    for topic in blocked_topics:
        cleaned = topic.strip().lower()
        if not cleaned:
            continue
        if re.search(rf"\b{re.escape(cleaned)}\b", lowered):
            return topic
    return None


def repair_json_string(raw: str) -> Any:
    """Repair common LLM JSON formatting mistakes and return the parsed object."""
    text = raw.strip()
    text = _CODE_FENCE_RE.sub("", text).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Extract first {...} or [...] block if surrounding prose exists
    start_obj = text.find("{")
    start_arr = text.find("[")
    starts = [i for i in (start_obj, start_arr) if i != -1]
    if starts:
        start = min(starts)
        end_char = "}" if text[start] == "{" else "]"
        end = text.rfind(end_char)
        if end > start:
            text = text[start : end + 1]

    # Remove trailing commas before } or ]
    text = _TRAILING_COMMA_RE.sub(r"\1", text)
    return json.loads(text)
