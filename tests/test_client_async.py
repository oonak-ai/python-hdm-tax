"""Asynchronous HDM.TAX client tests with httpx.MockTransport."""

from __future__ import annotations

import httpx
import pytest

from oonak_hdm_tax import (
    AsyncHdmTaxClient,
    HdmTokens,
    ReceiptItem,
    ReceiptRequest,
    ReceiptStatus,
    RefundItem,
    RefundRequest,
)


@pytest.mark.asyncio
async def test_async_client_print_get_refund_and_connection() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/0"):
            return httpx.Response(404, json={"success": False, "error": "Not found"})
        if path.endswith("/print"):
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "status": "printed",
                    "hdm_id": 501,
                    "receipt_number": "A-501",
                    "data": {"fiscal": "AFISC501"},
                },
            )
        if path.endswith("/501"):
            return httpx.Response(
                200,
                json={"success": True, "status": "confirmed", "hdm_id": 501},
            )
        if path.endswith("/refund"):
            return httpx.Response(
                200,
                json={"success": True, "status": "refunded", "hdm_id": 502},
            )
        return httpx.Response(400, json={"success": False, "error": "Unexpected"})

    async with AsyncHdmTaxClient(
        environment="sandbox",
        tokens=HdmTokens(sandbox="async_sb_token"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    ) as client:
        conn = await client.test_connection()
        assert conn.ok is True

        printed = await client.print_receipt(
            ReceiptRequest(
                unique_code="ASYNC501",
                card_amount=2500,
                items=(
                    ReceiptItem(
                        adg_code="6205",
                        good_code="SKU-ASYNC",
                        good_name="Async Shirt",
                        quantity=1,
                        price=2500,
                    ),
                ),
            )
        )
        assert printed.success is True
        assert printed.status is ReceiptStatus.CONFIRMED
        assert printed.hdm_id == 501

        fetched = await client.get(501)
        assert fetched.success is True
        assert fetched.status is ReceiptStatus.CONFIRMED

        refunded = await client.refund(
            RefundRequest(
                receipt_id=501,
                unique_code="ASYNCREF501",
                card_amount_for_return=2500,
                return_item_list=(RefundItem(receipt_product_id=0, quantity=1),),
            )
        )
        assert refunded.success is True
        assert refunded.status is ReceiptStatus.REFUNDED
