"""Synchronous HDM.TAX client tests with httpx.MockTransport."""

from __future__ import annotations

import json

import httpx
import pytest

from oonak_hdm_tax import (
    HdmEnvironment,
    HdmLanguage,
    HdmTaxClient,
    HdmTaxConfigurationError,
    HdmTaxValidationError,
    HdmTokens,
    ReceiptItem,
    ReceiptRequest,
    ReceiptStatus,
    RefundItem,
    RefundRequest,
)


def _make_item(**overrides: object) -> ReceiptItem:
    defaults: dict[str, object] = {
        "adg_code": "6205",
        "good_code": "SKU-1",
        "good_name": "Cotton Shirt",
        "quantity": 1,
        "price": 15000,
    }
    defaults.update(overrides)
    return ReceiptItem(**defaults)  # type: ignore[arg-type]


def test_print_receipt_success_and_headers() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["method"] = request.method
        captured["token"] = request.headers.get("X-Api-Token")
        captured["lang"] = request.headers.get("X-Language")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "success": True,
                "status": "printed",
                "hdm_id": 77,
                "receipt_number": "R-00077",
                "pdf_url": "https://hdm.tax/pdf/77",
                "receipt_date": "2026-12-24 12:00:00",
                "data": {
                    "fiscal": "FISC77",
                    "crn": "12345678",
                    "sn": "SN77",
                    "qr": "https://hdm.tax/qr/77",
                },
            },
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = HdmTaxClient(
        environment="sandbox",
        tokens=HdmTokens(sandbox="sb_token_123", live="live_token_999"),
        language="en",
        http_client=http,
    )

    assert "sb_token_123" not in repr(client)
    assert "live_token_999" not in repr(client)

    res = client.print_receipt(
        ReceiptRequest(
            unique_code="ORD202600077",
            card_amount=15000,
            partner_tin="01234567",
            items=(_make_item(),),
        )
    )

    assert captured["url"] == "https://hdm.tax/api/sandbox/hdm/print"
    assert captured["method"] == "POST"
    assert captured["token"] == "sb_token_123"
    assert captured["lang"] == "en"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["uniqueCode"] == "ORD202600077"
    assert body["partnerTin"] == "01234567"
    assert body["cardAmount"] == 15000.0

    assert res.success is True
    assert res.status is ReceiptStatus.CONFIRMED
    assert res.hdm_id == 77
    assert res.receipt_number == "R-00077"
    assert res.fiscal_code == "FISC77"
    assert res.crn == "12345678"
    assert res.pdf_url == "https://hdm.tax/pdf/77"
    assert res.environment is HdmEnvironment.SANDBOX


def test_refund_uses_lowercase_emarks_and_live_endpoint() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["token"] = request.headers.get("X-Api-Token")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "success": True,
                "status": "returned",
                "hdm_id": 88,
                "receipt_number": "REF-88",
            },
        )

    emark = "0104606203099999215abcde93xyz"
    http = httpx.Client(transport=httpx.MockTransport(handler))
    base_client = HdmTaxClient(
        environment="sandbox",
        tokens=HdmTokens(sandbox="sb_tok", live="live_tok"),
        http_client=http,
    )
    live_client = base_client.for_environment("live")

    res = live_client.refund(
        RefundRequest(
            receipt_id="77",
            unique_code="REF202600077",
            card_amount_for_return=15000,
            return_item_list=(RefundItem(receipt_product_id=0, quantity=1),),
            emarks=(emark,),
            language=HdmLanguage.RU,
        )
    )

    assert captured["url"] == "https://hdm.tax/api/hdm/refund"
    assert captured["token"] == "live_tok"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["receiptId"] == 77
    assert body["emarks"] == [emark]
    assert res.success is True
    assert res.status is ReceiptStatus.REFUNDED


def test_get_and_test_connection() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/0"):
            return httpx.Response(404, json={"success": False, "error": "Not found"})
        if request.url.path.endswith("/42"):
            return httpx.Response(
                200,
                json={"success": True, "status": "unconfirmed", "hdm_id": 42, "auto_retry": True},
            )
        return httpx.Response(500, text="server crash")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = HdmTaxClient(sandbox_token="sb_tok", http_client=http)

    conn = client.test_connection()
    assert conn.ok is True
    assert conn.http_status == 404

    pending = client.get(42)
    assert pending.status is ReceiptStatus.PENDING_CONFIRMATION
    assert pending.pending_confirmation is True
    assert pending.auto_retry is True
    assert pending.retryable is True

    with pytest.raises(HdmTaxValidationError):
        client.get(0)


def test_network_error_and_server_error_mark_pending_confirmation() -> None:
    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out with sb_secret_xyz")

    http = httpx.Client(transport=httpx.MockTransport(failing_handler))
    client = HdmTaxClient(sandbox_token="sb_secret_xyz", http_client=http)

    res = client.print_receipt(
        ReceiptRequest(unique_code="ORD1", cash_amount=500, items=(_make_item(price=500),))
    )
    assert res.success is False
    assert res.status is ReceiptStatus.PENDING_CONFIRMATION
    assert res.network_error is True
    assert res.retryable is True
    assert res.error is not None
    assert "sb_secret_xyz" not in res.error


def test_security_guards_https_and_traversal() -> None:
    live_http = HdmTaxClient(
        base_url="http://hdm.tax",
        environment="live",
        live_token="live_tok",
        allow_insecure_http=True,
    )
    with pytest.raises(HdmTaxConfigurationError):
        live_http.endpoint_url("print")

    sandbox_http_denied = HdmTaxClient(
        base_url="http://localhost:8000",
        environment="sandbox",
        sandbox_token="sb_tok",
        allow_insecure_http=False,
    )
    with pytest.raises(HdmTaxConfigurationError):
        sandbox_http_denied.endpoint_url("print")

    sandbox_http_allowed = HdmTaxClient(
        base_url="http://localhost:8000",
        environment="sandbox",
        sandbox_token="sb_tok",
        allow_insecure_http=True,
    )
    assert sandbox_http_allowed.endpoint_url("print") == "http://localhost:8000/api/sandbox/hdm/print"

    with pytest.raises(HdmTaxValidationError):
        sandbox_http_allowed.endpoint_url("../admin")

    with pytest.raises(HdmTaxConfigurationError):
        HdmTaxClient(base_url="https://user:pass@hdm.tax", sandbox_token="sb").endpoint_url("print")

    with pytest.raises(HdmTaxConfigurationError):
        HdmTaxClient(sandbox_token="bad\ntoken").print_receipt(
            ReceiptRequest(unique_code="ORD1", cash_amount=100, items=(_make_item(price=100),))
        )


def test_validation_rejects_bad_receipt_payloads() -> None:
    client = HdmTaxClient(sandbox_token="sb_tok")

    with pytest.raises(HdmTaxValidationError):
        client.print_receipt(ReceiptRequest(unique_code="ORD1", card_amount=100, items=()))

    with pytest.raises(HdmTaxValidationError):
        client.print_receipt(
            ReceiptRequest(unique_code="ORD1", card_amount=0, cash_amount=0, items=(_make_item(),))
        )

    with pytest.raises(HdmTaxValidationError):
        client.print_receipt(
            ReceiptRequest(
                unique_code="ORD1",
                card_amount=100,
                additional_discount=15000,
                items=(_make_item(price=15000),),
            )
        )


def test_http_401_422_and_500_error_parsing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/0"):
            return httpx.Response(401, json={"success": False, "error": "Invalid token sb_tok"})
        if request.url.path.endswith("/print"):
            return httpx.Response(
                422,
                json={
                    "success": False,
                    "error": "Validation failed",
                    "error_code": 188,
                    "errors": {"cardAmount": ["Must equal total"]},
                },
            )
        return httpx.Response(502, text="<html>Bad Gateway</html>")

    with HdmTaxClient(
        sandbox_token="sb_tok",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    ) as client:
        conn = client.test_connection()
        assert conn.ok is False
        assert conn.http_status == 401
        assert "sb_tok" not in conn.message

        err_422 = client.print_receipt(
            ReceiptRequest(unique_code="ORD422", card_amount=100, items=(_make_item(),))
        )
        assert err_422.success is False
        assert err_422.status is ReceiptStatus.FAILED
        assert err_422.error_code == "188"
        assert err_422.error_description is not None
        assert err_422.validation_errors == {"cardAmount": ["Must equal total"]}
        assert err_422.retryable is False

        err_502 = client.get(99)
        assert err_502.success is False
        assert err_502.status is ReceiptStatus.PENDING_CONFIRMATION
        assert err_502.network_error is True
        assert err_502.retryable is True
