"""Async FastAPI receipt service pattern using AsyncHdmTaxClient.

When FastAPI is installed, run with:
    uvicorn examples.fastapi_receipt_service:app --reload

When executed directly (`python examples/fastapi_receipt_service.py`), runs an
offline async self-test via httpx.MockTransport so no external services are needed.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Any

import httpx

from oonak_hdm_tax import (
    AsyncHdmTaxClient,
    HdmTokens,
    ReceiptItem,
    ReceiptRequest,
    ReceiptResponse,
    make_unique_code,
)


@dataclass(frozen=True)
class OrderFiscalPayload:
    order_id: int
    total_amd: float
    item_name: str
    adg_code: str = "6205"


async def issue_order_receipt(
    client: AsyncHdmTaxClient,
    payload: OrderFiscalPayload,
) -> ReceiptResponse:
    """Core async service function reusable from FastAPI routes or background workers."""
    return await client.print_receipt(
        ReceiptRequest(
            unique_code=make_unique_code(f"ORD{payload.order_id}"),
            card_amount=payload.total_amd,
            items=(
                ReceiptItem(
                    adg_code=payload.adg_code,
                    good_code=f"ORDER-{payload.order_id}",
                    good_name=payload.item_name,
                    quantity=1,
                    price=payload.total_amd,
                ),
            ),
        )
    )


def create_fastapi_app() -> Any:
    """Build a FastAPI app wired to a pooled AsyncHdmTaxClient lifespan."""
    from contextlib import asynccontextmanager

    from fastapi import FastAPI, HTTPException

    env_raw = os.environ.get("HDM_ENV", "sandbox").strip().lower()
    env = "live" if env_raw == "live" else "sandbox"
    hdm = AsyncHdmTaxClient(
        environment=env,
        tokens=HdmTokens(
            sandbox=os.environ.get("HDM_SANDBOX_TOKEN", ""),
            live=os.environ.get("HDM_LIVE_TOKEN", ""),
        ),
        language="hy",
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):  # type: ignore[no-untyped-def]
        try:
            yield
        finally:
            await hdm.aclose()

    app = FastAPI(title="HDM.TAX Receipt Service", lifespan=lifespan)

    @app.post("/orders/{order_id}/receipt")
    async def print_order_receipt(order_id: int, total_amd: float, item_name: str = "Order"):
        res = await issue_order_receipt(
            hdm,
            OrderFiscalPayload(order_id=order_id, total_amd=total_amd, item_name=item_name),
        )
        if not res.success and not res.pending_confirmation:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": res.error,
                    "error_code": res.error_code,
                    "description": res.error_description,
                },
            )
        return {
            "status": res.status.value,
            "hdm_id": res.hdm_id,
            "receipt_number": res.receipt_number,
            "fiscal_code": res.fiscal_code,
            "pdf_url": res.pdf_url,
            "pending_confirmation": res.pending_confirmation,
        }

    return app


async def _offline_self_test() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/sandbox/hdm/print"
        return httpx.Response(
            200,
            json={
                "success": True,
                "status": "confirmed",
                "hdm_id": 4042,
                "receipt_number": "1042",
                "pdf_url": "https://hdm.tax/receipts/4042.pdf",
                "data": {"receiptId": 1042, "fiscal": "FISC4042", "crn": "12345678"},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as transport_client:
        client = AsyncHdmTaxClient(
            environment="sandbox",
            tokens=HdmTokens(sandbox="demo-sandbox-token"),
            http_client=transport_client,
        )
        res = await issue_order_receipt(
            client,
            OrderFiscalPayload(order_id=42, total_amd=12500, item_name="Coffee Beans 1kg"),
        )
        assert res.success
        assert res.hdm_id == 4042
        assert res.fiscal_code == "FISC4042"
        print(
            f"Async FastAPI service check OK: receipt_number={res.receipt_number} "
            f"fiscal={res.fiscal_code} pdf={res.pdf_url}"
        )


if __name__ == "__main__":
    asyncio.run(_offline_self_test())
