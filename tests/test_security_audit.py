"""Adversarial security and regression tests for oonak-hdm-tax."""

from __future__ import annotations

import httpx
import pytest

from oonak_hdm_tax import (
    FakeHdmTaxClient,
    HdmEnvironment,
    HdmTaxClient,
    HdmTaxValidationError,
    HdmTokens,
    ReceiptItem,
    ReceiptRequest,
    ReceiptStatus,
    RefundItem,
    RefundRequest,
    redact_string,
)
from oonak_hdm_tax._serialization import parse_receipt_response


def test_redact_string_masks_bearer_basic_token_and_apikey_credentials() -> None:
    assert (
        redact_string("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.supersecret")
        == "Authorization: [REDACTED]"
    )
    assert redact_string("Authorization: Basic dXNlcjpwYXNz") == "Authorization: [REDACTED]"
    assert redact_string("Authorization: Token tok_live_12345") == "Authorization: [REDACTED]"
    assert redact_string("Authorization: ApiKey key_secret_99") == "Authorization: [REDACTED]"
    assert redact_string("X-Api-Token: hdm_secret_token") == "X-Api-Token: [REDACTED]"
    assert "supersecret" not in redact_string("Authorization: Bearer supersecret")


def test_failed_http_responses_never_map_to_confirmed_or_refunded() -> None:
    # Failed refund echoing original receipt's "printed" status must remain FAILED
    failed_refund = parse_receipt_response(
        422,
        {"success": False, "status": "printed", "error": "Cannot refund"},
        HdmEnvironment.SANDBOX,
        is_refund=True,
        raw_body="",
    )
    assert failed_refund.success is False
    assert failed_refund.status is ReceiptStatus.FAILED

    # Failed print echoing "confirmed" status must remain FAILED
    failed_print = parse_receipt_response(
        400,
        {"success": False, "status": "confirmed", "error": "Duplicate"},
        HdmEnvironment.SANDBOX,
        is_refund=False,
        raw_body="",
    )
    assert failed_print.success is False
    assert failed_print.status is ReceiptStatus.FAILED

    # Failed 500 echoing "printed" status must be PENDING_CONFIRMATION (never CONFIRMED)
    ambiguous_500 = parse_receipt_response(
        500,
        {"success": False, "status": "printed", "error": "Upstream error"},
        HdmEnvironment.SANDBOX,
        is_refund=False,
        raw_body="",
    )
    assert ambiguous_500.success is False
    assert ambiguous_500.status is ReceiptStatus.PENDING_CONFIRMATION


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "../admin",
        "%2e%2e/admin",
        "print?foo=bar",
        "print#frag",
        r"print\admin",
        "print\tfoo",
        "print\x7ffoo",
        "./print",
        "print//double",
    ],
)
def test_endpoint_url_rejects_traversal_query_fragment_and_control_chars(bad_path: str) -> None:
    client = HdmTaxClient(sandbox_token="sb-tok")
    try:
        with pytest.raises(HdmTaxValidationError):
            client.endpoint_url(bad_path)
    finally:
        client.close()


def test_fake_client_validates_language_and_supports_context_and_for_environment() -> None:
    item = ReceiptItem(adg_code="6205", good_code="A1", good_name="Shirt", quantity=1, price=1000)

    with FakeHdmTaxClient("sandbox") as fake:
        with pytest.raises(HdmTaxValidationError):
            fake.print_receipt(
                ReceiptRequest(
                    unique_code="BADLANG1",
                    cash_amount=1000,
                    items=(item,),
                    language="fr",  # type: ignore[arg-type]
                )
            )
        with pytest.raises(HdmTaxValidationError):
            fake.refund(
                RefundRequest(
                    receipt_id=1000,
                    unique_code="BADLANG2",
                    cash_amount_for_return=1000,
                    return_item_list=(RefundItem(receipt_product_id=0, quantity=1),),
                    language="de",  # type: ignore[arg-type]
                )
            )

        live_fake = fake.for_environment("live")
        res = live_fake.print_receipt(
            ReceiptRequest(unique_code="LIVE001", card_amount=1000, items=(item,))
        )
        assert res.success is True
        assert res.environment is HdmEnvironment.LIVE
        assert len(fake.printed_requests) == 1


def test_for_environment_does_not_close_parent_http_client() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"success": False, "error": "Not found"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    parent = HdmTaxClient(
        environment="sandbox",
        tokens=HdmTokens(sandbox="sb-tok", live="lv-tok"),
        http_client=http,
    )
    derived = parent.for_environment("live")
    derived.close()
    assert not http.is_closed
    assert parent.test_connection().ok is True
    http.close()


def test_idempotency_key_header_on_print_and_refund_allows_omitting_unique_code() -> None:
    seen_headers: list[dict[str, str]] = []
    seen_bodies: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        seen_bodies.append(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={"success": True, "status": "confirmed", "hdm_id": 55, "receipt_number": "55"},
        )

    item = ReceiptItem(adg_code="6205", good_code="A1", good_name="Shirt", quantity=1, price=1000)
    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http,
        HdmTaxClient(environment="sandbox", sandbox_token="sb-tok", http_client=http) as client,
    ):
        res = client.print_receipt(
            ReceiptRequest(idempotency_key="order-42-v1", card_amount=1000, items=(item,))
        )
        assert res.success is True
        assert seen_headers[0].get("idempotency-key") == "order-42-v1"
        assert "uniqueCode" not in seen_bodies[0]

        ref = client.refund(
            RefundRequest(
                receipt_id=55,
                idempotency_key="refund-42-v1",
                card_amount_for_return=1000,
                return_item_list=(RefundItem(receipt_product_id=0, quantity=1),),
            )
        )
        assert ref.success is True
        assert seen_headers[1].get("idempotency-key") == "refund-42-v1"
        assert "uniqueCode" not in seen_bodies[1]

        with pytest.raises(HdmTaxValidationError):
            client.print_receipt(
                ReceiptRequest(idempotency_key="bad\r\nheader", card_amount=1000, items=(item,))
            )
