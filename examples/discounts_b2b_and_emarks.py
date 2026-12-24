"""Discounts, SRC-exact line pricing, B2B buyer TIN, split payments, and eMarks.

Demonstrates how to avoid Armenian SRC rounding mismatches (error 188/189) when
applying percentage or fixed bundle discounts.
"""

from __future__ import annotations

from oonak_hdm_tax import (
    FakeHdmTaxClient,
    ReceiptItem,
    ReceiptRequest,
    calculate_exact_line_pricing,
    make_unique_code,
    round_money,
    sanitize_adg_code,
    sanitize_text,
    validate_emarks,
    validate_partner_tin,
)


def main() -> None:
    # Suppose a customer buys 3 bottles normally 10,000 AMD gross, discounted to 8,500 AMD.
    # 8500 / 3 = 2833.3333..., which cannot be represented cleanly without a line discount.
    pricing = calculate_exact_line_pricing(quantity=3, gross_total=10000, target_total=8500)
    computed_total = round_money(round_money(pricing.price * 3) - (pricing.discount or 0.0))
    assert computed_total == 8500.0, f"Unexpected total: {computed_total}"
    print(
        f"Exact line pricing: unit_price={pricing.price} discount={pricing.discount} "
        f"discount_type={pricing.discount_type} -> net={computed_total} AMD"
    )

    # Validate B2B buyer TIN (exact 8 digits) and eMarks (29-128 UTF-8 bytes)
    buyer_tin = validate_partner_tin("01234567")
    emarks = tuple(
        validate_emarks(
            [
                "010485000123456721ABCDEF000001",
                "010485000123456721ABCDEF000002",
                "010485000123456721ABCDEF000003",
            ]
        )
    )

    # Split payment: 3,500 AMD cash + 5,000 AMD card = 8,500 AMD
    request = ReceiptRequest(
        unique_code=make_unique_code("B2B-INV-2026-0091"),
        partner_tin=buyer_tin,
        cash_amount=3500,
        card_amount=5000,
        items=(
            ReceiptItem(
                adg_code=sanitize_adg_code(" 2201.10 "),
                good_code=sanitize_text("WATER-05L", fallback="ITEM"),
                good_name=sanitize_text("<b>Sparkling Mineral Water</b> 0.5L"),
                quantity=3,
                price=pricing.price,
                discount=pricing.discount,
                discount_type=pricing.discount_type,
                emarks=emarks,
            ),
        ),
    )

    fake = FakeHdmTaxClient()
    res = fake.print_receipt(request)
    assert res.success
    print(
        f"B2B receipt confirmed: receipt_number={res.receipt_number} "
        f"partner_tin={buyer_tin} emarks={len(emarks)}"
    )


if __name__ == "__main__":
    main()
