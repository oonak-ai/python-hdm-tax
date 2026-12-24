"""Tests for secret redaction and SRC error metadata."""

from __future__ import annotations

from oonak_hdm_tax import (
    REDACTED_PLACEHOLDER,
    HdmTaxError,
    HdmTokens,
    ReceiptResponse,
    ReceiptStatus,
    describe_error_code,
    is_retryable_error_code,
    redact_dict,
    redact_string,
)


def test_redact_string_and_dict() -> None:
    secret = "super-secret-token-value-12345"
    text = f"Failed auth X-Api-Token: {secret} and token={secret}"
    masked = redact_string(text, [secret])
    assert secret not in masked
    assert REDACTED_PLACEHOLDER in masked

    payload = {
        "api_token": secret,
        "nested": {"Authorization": "Bearer abc123", "note": f"raw {secret}"},
        "list": [secret, "ok"],
    }
    redacted = redact_dict(payload, [secret])
    assert redacted["api_token"] == REDACTED_PLACEHOLDER
    assert redacted["nested"]["Authorization"] == REDACTED_PLACEHOLDER
    assert secret not in redacted["nested"]["note"]
    assert redacted["list"] == [REDACTED_PLACEHOLDER, "ok"]


def test_tokens_repr_masks_secrets() -> None:
    tokens = HdmTokens(sandbox="sb_secret_123", live="lv_secret_456")
    rendered = repr(tokens)
    assert "sb_secret_123" not in rendered
    assert "lv_secret_456" not in rendered
    assert REDACTED_PLACEHOLDER in rendered


def test_error_codes_and_exceptions() -> None:
    assert describe_error_code("101") is not None
    assert describe_error_code(188) is not None
    assert describe_error_code("9999") is None
    assert describe_error_code(None) is None

    assert is_retryable_error_code("101") is True
    assert is_retryable_error_code(500) is True
    assert is_retryable_error_code("188") is False

    err = HdmTaxError.invalid_configuration("Bad token secret123", secrets=["secret123"])
    assert "secret123" not in str(err)
    assert err.kind == "configuration"

    resp = ReceiptResponse(
        success=False,
        status=ReceiptStatus.FAILED,
        error="Payment mismatch",
        error_code="188",
        http_status=422,
    )
    api_err = HdmTaxError.from_response(resp)
    assert api_err.kind == "api"
    assert api_err.http_status == 422
    assert api_err.error_code == "188"
    assert api_err.response is resp
