# `oonak-hdm-tax`

[![PyPI version](https://img.shields.io/pypi/v/oonak-hdm-tax.svg)](https://pypi.org/project/oonak-hdm-tax/)
[![Python versions](https://img.shields.io/pypi/pyversions/oonak-hdm-tax.svg)](https://pypi.org/project/oonak-hdm-tax/)
[![Typing: PEP 561](https://img.shields.io/badge/typing-typed-blue.svg)](https://peps.python.org/pep-0561/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](./LICENSE)
[![CI](https://github.com/oonak-ai/python-hdm-tax/actions/workflows/ci.yml/badge.svg)](https://github.com/oonak-ai/python-hdm-tax/actions/workflows/ci.yml)

Typed **synchronous and asynchronous** Python SDK for **[HDM.TAX](https://hdm.tax)** — Armenia's State Revenue Committee (SRC / ՊԵԿ) electronic fiscal receipt (e-HDM) gateway.

Built for **FastAPI**, **Django**, **Flask**, Celery workers, Telegram bots, and Python 3.10+ backends.

- **PyPI:** [pypi.org/project/oonak-hdm-tax](https://pypi.org/project/oonak-hdm-tax/)
- **Hub:** [oonatools.oonak.ai/tools/python-hdm-tax](https://oonatools.oonak.ai/tools/python-hdm-tax)
- **Examples:** [`examples/`](./examples/)
- **Support:** `hello@oonak.ai` · [oonatools.oonak.ai/contact](https://oonatools.oonak.ai/contact/)
- **License:** MIT (`Oonak / Future Systems LLC`)

## Table of Contents

- [Features](#features)
- [Installation](#installation)
- [Quick Start (Sync — Django / Flask / Scripts)](#quick-start-sync--django--flask--scripts)
- [Quick Start (Async — FastAPI)](#quick-start-async--fastapi)
- [Production Recipes](#production-recipes)
  - [Discounts & SRC-Exact Line Pricing](#discounts--src-exact-line-pricing)
  - [B2B Receipts (`partner_tin`), Split Payments & eMarks](#b2b-receipts-partner_tin-split-payments--emarks)
  - [Full & Partial Fiscal Refunds](#full--partial-fiscal-refunds)
  - [Handling Timeouts, 5xx & `pending_confirmation`](#handling-timeouts-5xx--pending_confirmation)
  - [Switching Between Sandbox and Live](#switching-between-sandbox-and-live)
  - [Error Handling & SRC Error Dictionary](#error-handling--src-error-dictionary)
  - [Unit Testing with `FakeHdmTaxClient`](#unit-testing-with-fakehdmtaxclient)
- [Runnable Examples](#runnable-examples)
- [API Overview](#api-overview)
- [Development](#development)

## Features

- **Sync & Async clients** (`HdmTaxClient` and `AsyncHdmTaxClient`) powered by `httpx` with strict TLS verification (`verify=True`) and HTTP redirects disabled.
- **Full SRC e-HDM lifecycle:** `print_receipt`, full/partial `refund`, receipt status lookup `get`, and non-destructive `test_connection`.
- **Sandbox & Live isolation** via `HdmTokens(sandbox=..., live=...)` and `client.for_environment("live")`. Live mode unconditionally enforces HTTPS.
- **SRC-exact validation & helpers:** `Decimal` half-up rounding (`round_money`, `round_quantity`), `calculate_exact_line_pricing`, `sanitize_adg_code`, `sanitize_text`, `make_unique_code`, `validate_partner_tin` (8-digit B2B TIN), and `validate_emarks` (29–128 UTF-8 bytes).
- **Secret redaction by default:** API tokens are automatically masked in `__repr__`, exception messages, and parsed `raw` API payloads.
- **Drop-in `FakeHdmTaxClient`** for fast, offline unit tests that still validate every SRC schema rule locally.

## Installation

```bash
pip install oonak-hdm-tax
```

Requires **Python 3.10+**. Runtime dependency: `httpx`.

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
    language="hy",  # "hy" | "en" | "ru"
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
        print("HDM ID:", receipt.hdm_id)
        print("Receipt #:", receipt.receipt_number)
        print("Fiscal code:", receipt.fiscal_code)
        print("QR payload:", receipt.qr)
        print("PDF URL:", receipt.pdf_url)
```

## Quick Start (Async — FastAPI)

Share a single `AsyncHdmTaxClient` across your application lifecycle to reuse pooled TLS connections:

```python
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from oonak_hdm_tax import (
    AsyncHdmTaxClient,
    HdmTokens,
    ReceiptItem,
    ReceiptRequest,
)

hdm = AsyncHdmTaxClient(
    environment=os.environ.get("HDM_ENV", "sandbox"),
    tokens=HdmTokens(
        sandbox=os.environ.get("HDM_SANDBOX_TOKEN", ""),
        live=os.environ.get("HDM_LIVE_TOKEN", ""),
    ),
)

@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        yield
    finally:
        await hdm.aclose()

app = FastAPI(lifespan=lifespan)

@app.post("/orders/{order_id}/receipt")
async def issue_receipt(order_id: int, total_amd: float):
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
    if not res.success and not res.pending_confirmation:
        raise HTTPException(status_code=422, detail=res.error or res.error_description)

    return {
        "status": res.status.value,
        "hdm_id": res.hdm_id,
        "receipt_number": res.receipt_number,
        "fiscal_code": res.fiscal_code,
        "pdf_url": res.pdf_url,
        "pending_confirmation": res.pending_confirmation,
    }
```

## Production Recipes

### Discounts & SRC-Exact Line Pricing

Armenian SRC strictly enforces `round(price * quantity, 2) - discount == paid_total` (otherwise it rejects the receipt with error `188` or `189`). Use `calculate_exact_line_pricing` whenever you have coupons, fractional quantities, or bundle totals that don't divide evenly:

```python
from oonak_hdm_tax import ReceiptItem, calculate_exact_line_pricing

# 3 items normally 10,000 AMD total, discounted to 8,500 AMD:
pricing = calculate_exact_line_pricing(quantity=3, gross_total=10000, target_total=8500)

item = ReceiptItem(
    adg_code="6205",
    good_code="BUNDLE-3",
    good_name="T-Shirt 3-Pack",
    quantity=3,
    price=pricing.price,
    discount=pricing.discount,
    discount_type=pricing.discount_type,  # 4 (fixed line discount) when diff > 0
)
```

### B2B Receipts (`partner_tin`), Split Payments & eMarks

```python
from oonak_hdm_tax import ReceiptItem, ReceiptRequest, make_unique_code, sanitize_adg_code

request = ReceiptRequest(
    unique_code=make_unique_code("INV-2026-0091"),  # -> "INV20260091"
    partner_tin="01234567",                         # exact 8-digit buyer TIN for B2B
    cash_amount=5000,
    card_amount=10000,                              # split: 5,000 cash + 10,000 card
    items=(
        ReceiptItem(
            adg_code=sanitize_adg_code(" 2201.10 "),
            good_code="WATER-05",
            good_name="Mineral Water 0.5L",
            quantity=1,
            price=15000,
            emarks=("010485000123456721ABCDEF1234567890",),  # 29-128 UTF-8 bytes
        ),
    ),
)
```

### Full & Partial Fiscal Refunds

Every returned item references its 0-based `receipt_product_id` position on the original receipt (and if the original receipt contained `emarks`, pass the returned `emarks` on the `RefundRequest`):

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

### Handling Timeouts, 5xx & `pending_confirmation`

Fiscal receipt creation is **not** blindly retryable with a new `unique_code`: if a network timeout or HTTP 5xx occurs after SRC accepted the receipt, creating a second receipt would double-report revenue.

When an ambiguous failure occurs, the SDK returns `ReceiptResponse(success=False, status=ReceiptStatus.PENDING_CONFIRMATION, pending_confirmation=True, retryable=True)`:

```python
from oonak_hdm_tax import ReceiptStatus

res = hdm.print_receipt(request)

if res.status is ReceiptStatus.CONFIRMED:
    save_receipt(order_id, res)
elif res.status is ReceiptStatus.PENDING_CONFIRMATION:
    # Keep the SAME unique_code! If res.hdm_id is set, poll with hdm.get(res.hdm_id)
    # in a background job before deciding whether to retry with the same unique_code.
    schedule_reconciliation(order_id, hdm_id=res.hdm_id, unique_code=request.unique_code)
else:
    # Terminal validation/business error (e.g. invalid ADG code or mismatched totals)
    log_receipt_failure(order_id, code=res.error_code, reason=res.error_description or res.error)
```

### Switching Between Sandbox and Live

Create one client holding both tokens, then derive a scoped client sharing the underlying `httpx` connection pool:

```python
live_hdm = hdm.for_environment("live")
sandbox_hdm = hdm.for_environment("sandbox")
```

### Error Handling & SRC Error Dictionary

- **Pre-flight errors** raise typed exceptions before any network request is made:
  - `HdmTaxConfigurationError` — missing token, invalid `environment`, or non-HTTPS `base_url` in live mode.
  - `HdmTaxValidationError` — invalid `unique_code`, bad 8-digit `partner_tin`, out-of-range `emarks`, negative prices, or empty items.
- **API & transport results** are returned as normalized `ReceiptResponse` objects (or convert a failed response into an exception with `raise HdmTaxError.from_response(res)`).
- Inspect SRC error codes programmatically with `describe_error_code(code)` and `is_retryable_error_code(code)`.

### Unit Testing with `FakeHdmTaxClient`

`FakeHdmTaxClient` runs the exact same request serialization & SRC validation rules as the real client, records all requests, and supports scripted failure/status scenarios:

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
assert res.receipt_number == "FAKE-1000"
assert len(fake.printed_requests) == 1
```

## Runnable Examples

All examples in [`examples/`](./examples/) run offline out of the box (no live credentials required) and support real HDM.TAX Sandbox tokens via environment variables:

| Example | What it demonstrates |
|---|---|
| [`examples/basic_sync_and_refund.py`](./examples/basic_sync_and_refund.py) | Sync `print_receipt`, `get`, partial `refund`, and `pending_confirmation` handling |
| [`examples/discounts_b2b_and_emarks.py`](./examples/discounts_b2b_and_emarks.py) | `calculate_exact_line_pricing`, B2B `partner_tin`, split cash/card payments, and `emarks` |
| [`examples/fastapi_receipt_service.py`](./examples/fastapi_receipt_service.py) | FastAPI `lifespan` + `AsyncHdmTaxClient` endpoint with offline self-check |
| [`examples/django_celery_task.py`](./examples/django_celery_task.py) | Idempotent background task pattern with retry classification & SRC error handling |

## API Overview

| Symbol | Purpose |
|---|---|
| `HdmTaxClient` / `AsyncHdmTaxClient` | Sync & async HTTP clients (`print_receipt`, `refund`, `get`, `test_connection`, `for_environment`) |
| `FakeHdmTaxClient` | Offline test double with full SRC schema validation |
| `HdmTokens`, `HdmEnvironment`, `HdmLanguage` | Token container (redacted in `repr`) and strict enums |
| `ReceiptRequest`, `ReceiptItem`, `RefundRequest`, `RefundItem` | Immutable request dataclasses |
| `ReceiptResponse`, `ReceiptStatus`, `ConnectionResult` | Normalized immutable response models |
| `calculate_exact_line_pricing`, `round_money`, `round_quantity` | `Decimal` half-up SRC pricing helpers |
| `sanitize_adg_code`, `sanitize_text`, `make_unique_code`, `validate_partner_tin`, `validate_emarks` | Input sanitization & validation helpers |
| `HdmTaxError`, `HdmTaxConfigurationError`, `HdmTaxValidationError`, `HdmTaxApiError`, `describe_error_code`, `is_retryable_error_code` | Typed exceptions & SRC error code utilities |
| `redact_string`, `redact_dict`, `redact_value` | Secret redaction helpers for safe logging |

## Development

```bash
pip install -e ".[dev]"
ruff check src tests examples
mypy src
pytest -v
```
