"""Tests for FakeHdmTaxClient."""

from __future__ import annotations

import pytest

from oonak_hdm_tax import (
    FakeHdmTaxClient,
    HdmTaxValidationError,
    ReceiptItem,
    ReceiptRequest,
    ReceiptResponse,
    ReceiptStatus,
    RefundItem,
    RefundRequest,
)


def test_fake_client_records_and_validates() -> None:
    fake = FakeHdmTaxClient()
    assert fake.test_connection().ok is True

    req = ReceiptRequest(
        unique_code="FAKE001",
        cash_amount=3000,
        items=(
            ReceiptItem(
                adg_code="6205",
                good_code="G1",
                good_name="Tea",
                quantity=1,
                price=3000,
            ),
        ),
    )
    res = fake.print_receipt(req)
    assert res.success is True
    assert res.hdm_id == 1000
    assert len(fake.printed_requests) == 1
    assert fake.get(1000).receipt_number == "FAKE-1000"
    assert fake.get(99999).success is False

    ref = fake.refund(
        RefundRequest(
            receipt_id=1000,
            unique_code="FAKEREF001",
            cash_amount_for_return=3000,
            return_item_list=(RefundItem(receipt_product_id=0, quantity=1),),
        )
    )
    assert ref.status is ReceiptStatus.REFUNDED
    assert len(fake.refund_requests) == 1

    fake.queue_response(
        ReceiptResponse(
            success=False,
            status=ReceiptStatus.FAILED,
            error="Simulated failure",
            http_status=422,
        )
    )
    queued = fake.print_receipt(req)
    assert queued.success is False
    assert queued.error == "Simulated failure"

    with pytest.raises(HdmTaxValidationError):
        fake.print_receipt(ReceiptRequest(unique_code="bad code!", cash_amount=10, items=()))
