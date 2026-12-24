# `oonak-hdm-tax` Examples

Every example runs cleanly offline using `FakeHdmTaxClient` or `httpx.MockTransport` — and switches to the real HDM.TAX Sandbox when `HDM_SANDBOX_TOKEN` is set in the environment where applicable.

## Run Locally

```bash
pip install oonak-hdm-tax

python examples/basic_sync_and_refund.py
python examples/discounts_b2b_and_emarks.py
python examples/fastapi_receipt_service.py
python examples/django_celery_task.py
```

## Included Examples

1. **[`basic_sync_and_refund.py`](./basic_sync_and_refund.py)** — Full sync lifecycle: `test_connection`, `print_receipt`, `get`, and partial `refund`.
2. **[`discounts_b2b_and_emarks.py`](./discounts_b2b_and_emarks.py)** — Exact SRC line pricing (`calculate_exact_line_pricing`), 8-digit B2B `partner_tin`, split cash + card payments, and eMark validation.
3. **[`fastapi_receipt_service.py`](./fastapi_receipt_service.py)** — Production FastAPI `lifespan` + `AsyncHdmTaxClient` integration (also includes a runnable async self-test when executed directly).
4. **[`django_celery_task.py`](./django_celery_task.py)** — Idempotent background job pattern for Django/Celery handling `CONFIRMED`, `PENDING_CONFIRMATION`, and retryable vs. terminal SRC error codes.
