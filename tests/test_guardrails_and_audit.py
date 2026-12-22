"""Regression tests for PII redaction, blocked topics, and JSON schema repair."""

from services.gateway.app.guardrails import (
    check_blocked_topics,
    redact_pii,
    repair_json_string,
)


def test_redact_pii_masks_email_ssn_card_phone_and_keys() -> None:
    raw = (
        "Email me at user@example.com, SSN 123-45-6789, "
        "card 4111-1111-1111-1111, phone 555-123-4567, "
        "key tmt_abcdef1234567890."
    )
    redacted = redact_pii(raw)
    assert "user@example.com" not in redacted
    assert "123-45-6789" not in redacted
    assert "4111-1111-1111-1111" not in redacted
    assert "555-123-4567" not in redacted
    assert "tmt_abcdef1234567890" not in redacted
    assert "[REDACTED_EMAIL]" in redacted
    assert "[REDACTED_SSN]" in redacted
    assert "[REDACTED_CARD]" in redacted
    assert "[REDACTED_PHONE]" in redacted
    assert "[REDACTED_API_KEY]" in redacted


def test_check_blocked_topics() -> None:
    assert check_blocked_topics("How to invest in Crypto?", ["crypto", "gambling"]) == "crypto"
    assert check_blocked_topics("Tell me about cryptography", ["crypto"]) is None
    assert check_blocked_topics("Hello world", ["crypto"]) is None


def test_repair_json_string() -> None:
    fenced = '```json\n{"status": "ok", "count": 2,}\n```'
    assert repair_json_string(fenced) == {"status": "ok", "count": 2}

    wrapped = 'Sure! Here is the JSON: {"refund": true, "amount": 100,} hope that helps.'
    assert repair_json_string(wrapped) == {"refund": True, "amount": 100}
