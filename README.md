# `oonak-hdm-tax`

Typed **synchronous and asynchronous** Python SDK for **[HDM.TAX](https://hdm.tax)** — Armenia's State Revenue Committee (SRC / ՊԵԿ) electronic fiscal receipt (e-HDM) gateway.

Built for **FastAPI**, **Django**, **Flask**, Celery workers, Telegram bots, and Python 3.10+ backends.

- PyPI: [pypi.org/project/oonak-hdm-tax](https://pypi.org/project/oonak-hdm-tax/)
- Hub: [oonatools.oonak.ai/tools/python-hdm-tax](https://oonatools.oonak.ai/tools/python-hdm-tax)
- Support: `hello@oonak.ai` · [oonatools.oonak.ai/contact](https://oonatools.oonak.ai/contact/)
- License: MIT (`Oonak / Future Systems LLC`)

## Features

- **Sync & Async clients** (`HdmTaxClient` and `AsyncHdmTaxClient`) powered by `httpx` with strict TLS verification (`verify=True`) and redirects disabled.
- **Full SRC e-HDM lifecycle:** `print_receipt`, full/partial `refund`, receipt lookup `get`, and non-destructive `test_connection`.
- **Sandbox & Live isolation** via `HdmTokens(sandbox=..., live=...)` and `client.for_environment("live")`.
- **SRC-exact validation & helpers:** `Decimal` half-up rounding, `calculate_exact_line_pricing`, `sanitize_adg_code`, `validate_partner_tin` (8-digit B2B TIN), `validate_emarks` (29–128 bytes), and `make_unique_code`.
- **Secret redaction by default:** tokens are redacted in `__repr__`, exceptions, and parsed `raw` responses.
- **Drop-in `FakeHdmTaxClient`** for fast, offline unit tests in your application.

## Installation

```bash
pip install oonak-hdm-tax
```

## Quick Start (Sync — Django / Flask / Scripts)

```python
import os
from oonak_hdm_tax import (
    HdmTaxClient,
    HdmTokens,
    ReceiptItem,
    ReceiptRequest,
)

with HdmTaxClient(
    environment="sandbox",  # switch to "live" in production
    tokens=HdmTokens(
        sandbox=os.environ["HDM_SANDBOX_TOKEN"],
        live=os.environ.get("HDM_LIVE_TOKEN", ""),
    ),
    language="hy",
) as hdm:
    conn = hdm.test_connection()
    assert conn.ok, conn.message

    receipt = hdm.print_receipt(
        ReceiptRequest(
            unique_code="ORD202600042",
            card_amount=15000,
            items=(
                ReceiptItem(
                    adg_code="6205",
                    good_code="SKU-42",
                    good_name="Cotton Shirt",
                    quantity=1,
                    price=15000,
                ),
            ),
        )
    )

    if receipt.success:
        print("Receipt #:", receipt.receipt_number)
        print("Fiscal code:", receipt.fiscal_code)
        print("PDF:", receipt.pdf_url)
```

## Quick Start (Async — FastAPI)

```python
import os
from oonak_hdm_tax import (
    AsyncHdmTaxClient,
    HdmTokens,
    ReceiptItem,
    ReceiptRequest,
)

async def issue_receipt(order_id: int, total_amd: float) -> dict:
    async with AsyncHdmTaxClient(
        environment="live",
        tokens=HdmTokens(live=os.environ["HDM_LIVE_TOKEN"]),
    ) as hdm:
        res = await hdm.print_receipt(
            ReceiptRequest(
                unique_code=f"ORD{order_id}",
                card_amount=total_amd,
                items=(
                    ReceiptItem(
                        adg_code="6205",
                        good_code=f"ORDER-{order_id}",
                        good_name=f"Order #{order_id}",
                        quantity=1,
                        price=total_amd,
                    ),
                ),
            )
        )
        return {
            "status": res.status.value,
            "receipt_number": res.receipt_number,
            "pdf_url": res.pdf_url,
        }
```

## Partial or Full Fiscal Refunds

```python
from oonak_hdm_tax import RefundItem, RefundRequest

refund = hdm.refund(
    RefundRequest(
        receipt_id=receipt.hdm_id,
        unique_code="REF202600042",
        card_amount_for_return=15000,
        return_item_list=(RefundItem(receipt_product_id=0, quantity=1),),
    )
)
```

## Unit Testing Your App with `FakeHdmTaxClient`

```python
from oonak_hdm_tax import FakeHdmTaxClient, ReceiptItem, ReceiptRequest

fake = FakeHdmTaxClient()
res = fake.print_receipt(
    ReceiptRequest(
        unique_code="TEST001",
        cash_amount=1000,
        items=(ReceiptItem(adg_code="6205", good_code="A1", good_name="Item", quantity=1, price=1000),),
    )
)
assert res.success
assert len(fake.printed_requests) == 1
```

## Development

```bash
pip install -e ".[dev]"
ruff check src tests
mypy src
pytest -v
```
