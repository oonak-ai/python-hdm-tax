"""Full sync lifecycle: test_connection, print_receipt, get, and partial refund.

Runs offline via FakeHdmTaxClient by default. Set HDM_SANDBOX_TOKEN to hit the
real HDM.TAX Sandbox API instead.
"""

from __future__ import annotations

import os
import time

from oonak_hdm_tax import (
    FakeHdmTaxClient,
    HdmTaxClient,
    HdmTokens,
    ReceiptItem,
    ReceiptRequest,
    ReceiptStatus,
    RefundItem,
    RefundRequest,
    make_unique_code,
)


def run_demo(client: HdmTaxClient | FakeHdmTaxClient) -> None:
    conn = client.test_connection()
    print(f"Connection check: ok={conn.ok} ({conn.message})")
    if not conn.ok:
        raise SystemExit(1)

    order_code = make_unique_code(f"DEMO{int(time.time())}")

    # 1. Print a 2-line card receipt
    printed = client.print_receipt(
        ReceiptRequest(
            unique_code=order_code,
            card_amount=18500,
            items=(
                ReceiptItem(
                    adg_code="6205",
                    good_code="SKU-SHIRT",
                    good_name="Cotton Shirt",
                    quantity=1,
                    price=15000,
                ),
                ReceiptItem(
                    adg_code="6115",
                    good_code="SKU-SOCKS",
                    good_name="Wool Socks",
                    quantity=1,
                    price=3500,
                ),
            ),
        )
    )
    print(
        f"Printed: status={printed.status.value} hdm_id={printed.hdm_id} "
        f"receipt_number={printed.receipt_number} fiscal={printed.fiscal_code}"
    )

    if printed.status is not ReceiptStatus.CONFIRMED or printed.hdm_id is None:
        raise RuntimeError(f"Receipt was not confirmed: {printed.error}")

    # 2. Fetch the receipt back by HDM ID
    fetched = client.get(printed.hdm_id)
    print(f"Fetched #{fetched.hdm_id}: status={fetched.status.value} pdf={fetched.pdf_url}")

    # 3. Issue a partial refund for item index 1 (Wool Socks — 3,500 AMD)
    refunded = client.refund(
        RefundRequest(
            receipt_id=printed.hdm_id,
            unique_code=make_unique_code(f"REF{order_code}"),
            card_amount_for_return=3500,
            return_item_list=(RefundItem(receipt_product_id=1, quantity=1),),
        )
    )
    print(
        f"Refunded: status={refunded.status.value} "
        f"receipt_number={refunded.receipt_number} fiscal={refunded.fiscal_code}"
    )


def main() -> None:
    sandbox_token = os.environ.get("HDM_SANDBOX_TOKEN", "").strip()
    if sandbox_token:
        with HdmTaxClient(
            environment="sandbox",
            tokens=HdmTokens(sandbox=sandbox_token),
            language="en",
        ) as client:
            run_demo(client)
    else:
        print("HDM_SANDBOX_TOKEN not set -> running offline with FakeHdmTaxClient\n")
        run_demo(FakeHdmTaxClient())


if __name__ == "__main__":
    main()
