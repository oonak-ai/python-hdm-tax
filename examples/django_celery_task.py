"""Idempotent Django/Celery task pattern with retry & pending_confirmation handling.

Demonstrates how to classify HDM.TAX responses into:
- confirmed: persist fiscal receipt and stop
- pending_confirmation: schedule status poll (never generate a new unique_code)
- retryable error: retry with backoff using the SAME unique_code
- terminal error: alert operator and stop retrying
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from oonak_hdm_tax import (
    HdmTaxClient,
    HdmTokens,
    ReceiptItem,
    ReceiptRequest,
    ReceiptStatus,
    describe_error_code,
    is_retryable_error_code,
    make_unique_code,
)


@dataclass(frozen=True)
class TaskOutcome:
    action: str  # "saved" | "poll_pending" | "retry_later" | "dead_letter"
    detail: str


def process_order_receipt_task(
    client: HdmTaxClient,
    *,
    order_id: int,
    amount_amd: float,
    existing_hdm_id: int | None = None,
) -> TaskOutcome:
    """Idempotent worker task suitable for Celery, RQ, Dramatiq, or Django-Q."""
    # If a previous attempt timed out after returning an hdm_id, poll first
    if existing_hdm_id is not None:
        status_res = client.get(existing_hdm_id)
        if status_res.status is ReceiptStatus.CONFIRMED:
            return TaskOutcome("saved", f"Reconciled receipt #{status_res.receipt_number}")
        if status_res.status is ReceiptStatus.PENDING_CONFIRMATION:
            return TaskOutcome("poll_pending", f"Receipt {existing_hdm_id} still pending at SRC")

    # Deterministic unique_code ensures retries never issue duplicate receipts
    request = ReceiptRequest(
        unique_code=make_unique_code(f"ORD{order_id}"),
        card_amount=amount_amd,
        items=(
            ReceiptItem(
                adg_code="6205",
                good_code=f"ORD-{order_id}",
                good_name=f"Order #{order_id}",
                quantity=1,
                price=amount_amd,
            ),
        ),
    )
    res = client.print_receipt(request)

    if res.status is ReceiptStatus.CONFIRMED:
        return TaskOutcome("saved", f"Printed receipt #{res.receipt_number} ({res.fiscal_code})")

    if res.status is ReceiptStatus.PENDING_CONFIRMATION:
        return TaskOutcome(
            "poll_pending",
            f"Ambiguous response (HTTP {res.http_status}); reconcile with same unique_code",
        )

    if res.retryable or is_retryable_error_code(res.error_code):
        return TaskOutcome(
            "retry_later",
            f"Transient error {res.error_code}: {describe_error_code(res.error_code) or res.error}",
        )

    return TaskOutcome(
        "dead_letter",
        f"Terminal SRC error {res.error_code}: {res.error_description or res.error}",
    )


def main() -> None:
    scenarios: list[tuple[str, httpx.Response]] = [
        (
            "confirmed",
            httpx.Response(
                200,
                json={
                    "success": True,
                    "status": "confirmed",
                    "hdm_id": 901,
                    "receipt_number": "901",
                    "data": {"fiscal": "FISC901"},
                },
            ),
        ),
        ("gateway_504", httpx.Response(504, text="Gateway Timeout")),
        (
            "src_101_timeout",
            httpx.Response(400, json={"success": False, "error_code": "101", "error": "Timeout"}),
        ),
        (
            "src_183_bad_adg",
            httpx.Response(400, json={"success": False, "error_code": "183", "error": "Bad ADG"}),
        ),
    ]

    for name, mock_resp in scenarios:
        def _make_handler(resp: httpx.Response):  # type: ignore[no-untyped-def]
            return lambda _req: resp

        with httpx.Client(transport=httpx.MockTransport(_make_handler(mock_resp))) as http_client:
            client = HdmTaxClient(
                environment="sandbox",
                tokens=HdmTokens(sandbox="demo-sandbox-token"),
                http_client=http_client,
            )
            outcome = process_order_receipt_task(client, order_id=101, amount_amd=9900)
            print(f"[{name:16}] -> {outcome.action:13} | {outcome.detail}")


if __name__ == "__main__":
    main()
