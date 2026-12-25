"""Shared HDM.TAX serialization, URL/token validation, and response parsing."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlparse

from .errors import HdmTaxError, describe_error_code, is_retryable_error_code
from .redactor import redact_dict, redact_string
from .sanitizer import (
    round_money,
    round_quantity,
    sanitize_adg_code,
    sanitize_text,
    validate_emarks,
    validate_partner_tin,
    validate_unique_code,
)
from .types import (
    HdmEnvironment,
    HdmLanguage,
    ReceiptItem,
    ReceiptRequest,
    ReceiptResponse,
    ReceiptStatus,
    RefundRequest,
)

USER_AGENT = "OonaTools-Python-HdmTax/1.0.4"
DEFAULT_BASE_URL = "https://hdm.tax"

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_DIGITS_RE = re.compile(r"^\d+$")
_NEG_DIGITS_RE = re.compile(r"^-\d+$")
_SAFE_RECEIPT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SAFE_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def normalize_environment(env: HdmEnvironment | str | None) -> HdmEnvironment:
    if env is None:
        return HdmEnvironment.SANDBOX
    if isinstance(env, HdmEnvironment):
        return env
    normalized = str(env).strip().lower()
    if normalized == "sandbox":
        return HdmEnvironment.SANDBOX
    if normalized == "live":
        return HdmEnvironment.LIVE
    raise HdmTaxError.invalid_configuration(
        f'Unsupported HDM.TAX environment "{env}". Expected "sandbox" or "live".'
    )


def normalize_language(lang: HdmLanguage | str | None) -> HdmLanguage | None:
    if lang is None:
        return None
    if isinstance(lang, HdmLanguage):
        return lang
    normalized = str(lang).strip().lower()
    if not normalized:
        return None
    try:
        return HdmLanguage(normalized)
    except ValueError as exc:
        raise HdmTaxError.validation(
            f'Unsupported HDM.TAX language "{lang}". Expected "hy", "en", or "ru".'
        ) from exc


def path_prefix_for(env: HdmEnvironment) -> str:
    return "/api/hdm" if env is HdmEnvironment.LIVE else "/api/sandbox/hdm"


def assert_valid_base_url(
    base_url: str,
    environment: HdmEnvironment,
    *,
    allow_insecure_http: bool,
    secrets: Iterable[str] = (),
) -> None:
    if not base_url:
        raise HdmTaxError.invalid_configuration("HDM.TAX base_url is not configured.", secrets)
    if _CONTROL_CHARS_RE.search(base_url):
        raise HdmTaxError.invalid_configuration(
            "HDM.TAX base_url contains invalid control characters.",
            secrets,
        )
    if "\\" in base_url:
        raise HdmTaxError.invalid_configuration(
            "HDM.TAX base_url must not contain backslashes.",
            secrets,
        )

    parsed = urlparse(base_url)
    scheme = parsed.scheme.lower()
    if scheme not in ("https", "http") or not parsed.hostname:
        raise HdmTaxError.invalid_configuration(
            f'Invalid HDM.TAX base_url "{base_url}". Expected a valid https:// URL.',
            secrets,
        )

    if (
        parsed.username is not None
        or parsed.password is not None
        or "@" in base_url
        or parsed.query
        or parsed.fragment
        or "?" in base_url
        or "#" in base_url
    ):
        raise HdmTaxError.invalid_configuration(
            "HDM.TAX base_url must not contain userinfo, query parameters, or fragments.",
            secrets,
        )

    if environment is HdmEnvironment.LIVE and scheme != "https":
        raise HdmTaxError.invalid_configuration(
            "HDM.TAX live environment unconditionally requires an HTTPS base_url.",
            secrets,
        )

    if scheme != "https" and not allow_insecure_http:
        raise HdmTaxError.invalid_configuration(
            "HDM.TAX base_url requires HTTPS. Set allow_insecure_http=True "
            "only for local sandbox development.",
            secrets,
        )


def require_token(
    token: str,
    environment: HdmEnvironment,
    secrets: Iterable[str] = (),
) -> str:
    if not token:
        raise HdmTaxError.invalid_configuration(
            f'HDM.TAX API token for "{environment.value}" environment is not configured.',
            secrets,
        )
    if _CONTROL_CHARS_RE.search(token):
        raise HdmTaxError.invalid_configuration(
            f'HDM.TAX API token for "{environment.value}" environment contains '
            "invalid control characters.",
            secrets,
        )
    return token


def build_endpoint_url(
    base_url: str,
    path: str,
    environment: HdmEnvironment,
    *,
    allow_insecure_http: bool,
    secrets: Iterable[str] = (),
) -> str:
    if (
        not path
        or ".." in path
        or "\\" in path
        or "?" in path
        or "#" in path
        or "%" in path
        or _CONTROL_CHARS_RE.search(path)
    ):
        raise HdmTaxError.validation(
            "Endpoint path contains invalid traversal, query/fragment, or control characters."
        )
    stripped = path.lstrip("/")
    segments = stripped.split("/") if stripped else []
    if not segments or any(
        seg in ("", ".", "..") or not _SAFE_PATH_SEGMENT_RE.match(seg) for seg in segments
    ):
        raise HdmTaxError.validation(
            "Endpoint path contains invalid path segments."
        )
    assert_valid_base_url(
        base_url,
        environment,
        allow_insecure_http=allow_insecure_http,
        secrets=secrets,
    )
    return f"{base_url}{path_prefix_for(environment)}/{stripped}"


def normalize_idempotency_key(key: str | None) -> str | None:
    if key is None:
        return None
    if _CONTROL_CHARS_RE.search(key):
        raise HdmTaxError.validation("Idempotency-Key contains invalid control characters.")
    trimmed = key.strip()
    if not trimmed:
        return None
    if len(trimmed) > 255:
        raise HdmTaxError.validation("Idempotency-Key must be at most 255 characters long.")
    return trimmed


def build_headers(
    token: str,
    language: HdmLanguage | None,
    *,
    has_json_body: bool,
    idempotency_key: str | None = None,
) -> dict[str, str]:
    headers: dict[str, str] = {
        "X-Api-Token": token,
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if has_json_body:
        headers["Content-Type"] = "application/json"
    if language is not None:
        headers["X-Language"] = language.value
    if idempotency_key is not None:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def serialize_receipt_item(item: ReceiptItem) -> tuple[dict[str, Any], float]:
    adg_code = sanitize_adg_code(item.adg_code)
    if not adg_code:
        raise HdmTaxError.validation(
            "Item adg_code (ԱՏԳ) is required and must contain digits."
        )
    good_code = sanitize_text(item.good_code)
    if not good_code:
        raise HdmTaxError.validation("Item good_code is required.")
    good_name = sanitize_text(item.good_name)
    if not good_name:
        raise HdmTaxError.validation("Item good_name is required.")
    unit = sanitize_text(item.unit)
    if not unit:
        raise HdmTaxError.validation("Item unit is required.")

    quantity = round_quantity(item.quantity)
    if quantity <= 0:
        raise HdmTaxError.validation("Item quantity must be greater than zero.")
    price = round_money(item.price)
    if price <= 0:
        raise HdmTaxError.validation("Item price must be greater than zero.")
    if not _is_int(item.dep) or item.dep < 1:
        raise HdmTaxError.validation("Item department (dep) must be an integer >= 1.")

    discount: float | None = None
    if item.discount is not None:
        rounded_disc = round_money(item.discount)
        if item.discount < 0 or rounded_disc < 0:
            raise HdmTaxError.validation("Item discount cannot be negative.")
        discount = None if rounded_disc == 0 else rounded_disc

    discount_type: int | None = None
    if discount is not None:
        discount_type = 4 if item.discount_type is None else item.discount_type
        if not _is_int(discount_type) or discount_type < 1:
            raise HdmTaxError.validation("Item discount_type must be a positive integer.")

    additional_discount: float | None = None
    if item.additional_discount is not None:
        rounded_add = round_money(item.additional_discount)
        if item.additional_discount < 0 or rounded_add < 0:
            raise HdmTaxError.validation("Item additional_discount cannot be negative.")
        additional_discount = None if rounded_add == 0 else rounded_add

    additional_discount_type: int | None = None
    if additional_discount is not None:
        additional_discount_type = (
            4 if item.additional_discount_type is None else item.additional_discount_type
        )
        if not _is_int(additional_discount_type) or additional_discount_type < 1:
            raise HdmTaxError.validation(
                "Item additional_discount_type must be a positive integer."
            )

    gross = round_money(price * quantity)
    if discount is not None and discount_type == 4 and discount >= gross:
        raise HdmTaxError.validation("Item fixed discount must be less than line gross total.")

    net = gross
    if discount is not None and discount_type == 4:
        net -= discount
    if additional_discount is not None and additional_discount_type == 4:
        net -= additional_discount
    net_total = round_money(max(0.0, net))

    emarks = validate_emarks(item.emarks)

    payload: dict[str, Any] = {
        "adgCode": adg_code,
        "dep": item.dep,
        "goodCode": good_code,
        "goodName": good_name,
        "quantity": quantity,
        "unit": unit,
        "price": price,
    }
    if discount is not None and discount_type is not None:
        payload["discount"] = discount
        payload["discountType"] = discount_type
    if additional_discount is not None and additional_discount_type is not None:
        payload["additionalDiscount"] = additional_discount
        payload["additionalDiscountType"] = additional_discount_type
    if emarks:
        payload["eMarks"] = emarks

    return payload, net_total


def serialize_receipt_request(request: ReceiptRequest) -> dict[str, Any]:
    if not request.items:
        raise HdmTaxError.validation("A fiscal receipt must contain at least one item.")

    serialized_items = [serialize_receipt_item(item) for item in request.items]
    cash_amount = round_money(request.cash_amount)
    card_amount = round_money(request.card_amount)
    pre_payment_amount = round_money(request.pre_payment_amount)
    partial_amount = round_money(request.partial_amount)

    if (
        cash_amount < 0
        or card_amount < 0
        or pre_payment_amount < 0
        or partial_amount < 0
    ):
        raise HdmTaxError.validation("Payment tender amounts cannot be negative.")
    if round_money(cash_amount + card_amount + pre_payment_amount + partial_amount) <= 0:
        raise HdmTaxError.validation("Total payment tender amount must be greater than zero.")

    if not _is_int(request.cashier_id) or request.cashier_id < 1:
        raise HdmTaxError.validation("cashier_id must be at least 1.")
    if not _is_int(request.mode) or request.mode < 1:
        raise HdmTaxError.validation("Receipt mode must be a positive integer.")

    additional_discount: float | None = None
    if request.additional_discount is not None:
        rounded_add = round_money(request.additional_discount)
        if request.additional_discount < 0 or rounded_add < 0:
            raise HdmTaxError.validation("Receipt additional_discount cannot be negative.")
        additional_discount = None if rounded_add == 0 else rounded_add

    additional_discount_type: int | None = None
    if additional_discount is not None:
        additional_discount_type = (
            16
            if request.additional_discount_type is None
            else request.additional_discount_type
        )
        if not _is_int(additional_discount_type) or additional_discount_type < 1:
            raise HdmTaxError.validation(
                "additional_discount_type must be a positive integer."
            )

    if additional_discount is not None and additional_discount_type in (4, 16):
        items_net_sum = round_money(sum(net for _, net in serialized_items))
        if additional_discount >= items_net_sum:
            raise HdmTaxError.validation(
                "Receipt fixed additional_discount must be less than the net sum of items."
            )

    idempotency_key = normalize_idempotency_key(request.idempotency_key)
    unique_code = (
        validate_unique_code(request.unique_code)
        if request.unique_code.strip() or idempotency_key is None
        else None
    )
    partner_tin = validate_partner_tin(request.partner_tin)
    emarks = validate_emarks(request.emarks)

    payload: dict[str, Any] = {
        "mode": request.mode,
        "cashierId": request.cashier_id,
        "cardAmount": card_amount,
        "cashAmount": cash_amount,
        "partialAmount": partial_amount,
        "prePaymentAmount": pre_payment_amount,
        "items": [item_payload for item_payload, _ in serialized_items],
    }
    if unique_code is not None:
        payload["uniqueCode"] = unique_code
    if additional_discount is not None and additional_discount_type is not None:
        payload["additionalDiscount"] = additional_discount
        payload["additionalDiscountType"] = additional_discount_type
    if partner_tin is not None:
        payload["partnerTin"] = partner_tin
    if emarks:
        payload["eMarks"] = emarks

    return payload


def serialize_refund_request(request: RefundRequest) -> dict[str, Any]:
    receipt_id: int | str
    if isinstance(request.receipt_id, str):
        if _CONTROL_CHARS_RE.search(request.receipt_id):
            raise HdmTaxError.validation("The receipt_id contains invalid control characters.")
        trimmed = request.receipt_id.strip()
        if not trimmed:
            raise HdmTaxError.validation(
                "The receipt_id of the original sale receipt is required."
            )
        if _DIGITS_RE.match(trimmed):
            numeric = int(trimmed)
            if numeric <= 0:
                raise HdmTaxError.validation("The receipt_id must be a positive integer.")
            receipt_id = numeric
        elif _NEG_DIGITS_RE.match(trimmed):
            raise HdmTaxError.validation("The receipt_id cannot be a negative number.")
        elif _SAFE_RECEIPT_ID_RE.match(trimmed):
            receipt_id = trimmed
        else:
            raise HdmTaxError.validation(
                "The receipt_id must be a positive integer or contain only ASCII letters, "
                "digits, hyphens, and underscores (max 64 characters)."
            )
    elif _is_int(request.receipt_id) and request.receipt_id > 0:
        receipt_id = request.receipt_id
    else:
        raise HdmTaxError.validation("The receipt_id must be a positive integer.")

    if not request.return_item_list:
        raise HdmTaxError.validation(
            "A refund request must include at least one item in return_item_list."
        )

    return_items: list[dict[str, Any]] = []
    for item in request.return_item_list:
        if not _is_int(item.receipt_product_id) or item.receipt_product_id < 0:
            raise HdmTaxError.validation(
                "Refund item receipt_product_id must be zero or greater (0-based index)."
            )
        qty = round_quantity(item.quantity)
        if qty <= 0:
            raise HdmTaxError.validation("Refund item quantity must be greater than zero.")
        return_items.append(
            {"receiptProductId": item.receipt_product_id, "quantity": qty}
        )

    cash_return = round_money(request.cash_amount_for_return)
    card_return = round_money(request.card_amount_for_return)
    prepay_return = round_money(request.pre_payment_amount_for_return)

    if cash_return < 0 or card_return < 0 or prepay_return < 0:
        raise HdmTaxError.validation("Refund tender amounts cannot be negative.")
    if round_money(cash_return + card_return + prepay_return) <= 0:
        raise HdmTaxError.validation("Total refund amount must be greater than zero.")

    idempotency_key = normalize_idempotency_key(request.idempotency_key)
    unique_code = (
        validate_unique_code(request.unique_code)
        if request.unique_code.strip() or idempotency_key is None
        else None
    )
    emarks = validate_emarks(request.emarks)

    payload: dict[str, Any] = {
        "receiptId": receipt_id,
        "cardAmountForReturn": card_return,
        "cashAmountForReturn": cash_return,
        "prePaymentAmountForReturn": prepay_return,
        "returnItemList": return_items,
    }
    if unique_code is not None:
        payload["uniqueCode"] = unique_code
    if emarks:
        # HDM.TAX refund endpoint expects lowercase `emarks`.
        payload["emarks"] = emarks

    return payload


def _resolve_receipt_status(
    api_status: str | None,
    *,
    success: bool,
    pending_confirmation: bool,
    auto_retry: bool,
    is_refund: bool,
) -> ReceiptStatus:
    normalized = api_status.strip().lower() if api_status else ""
    if normalized:
        if success and normalized in ("returned", "fully_returned", "refunded"):
            return ReceiptStatus.REFUNDED
        if success and normalized in ("printed", "completed", "confirmed"):
            return ReceiptStatus.REFUNDED if is_refund else ReceiptStatus.CONFIRMED
        if normalized in ("unconfirmed", "pending", "pending_confirmation", "in_progress"):
            return ReceiptStatus.PENDING_CONFIRMATION
        if normalized == "failed":
            return (
                ReceiptStatus.PENDING_CONFIRMATION
                if auto_retry
                else ReceiptStatus.FAILED
            )
    if success:
        return ReceiptStatus.REFUNDED if is_refund else ReceiptStatus.CONFIRMED
    if pending_confirmation or auto_retry:
        return ReceiptStatus.PENDING_CONFIRMATION
    return ReceiptStatus.FAILED


def _extract_validation_errors(body: dict[str, Any]) -> dict[str, list[str]]:
    raw_errors = body.get("errors")
    if not isinstance(raw_errors, dict):
        return {}
    out: dict[str, list[str]] = {}
    for field_name, messages in raw_errors.items():
        if isinstance(messages, list):
            out[str(field_name)] = [str(m) for m in messages]
        elif isinstance(messages, str):
            out[str(field_name)] = [messages]
    return out


def _extract_error_message(
    body: dict[str, Any],
    http_status: int,
    validation_errors: dict[str, list[str]],
) -> str:
    if isinstance(body.get("error"), str) and body["error"]:
        message = str(body["error"])
    elif isinstance(body.get("error_message"), str) and body["error_message"]:
        message = str(body["error_message"])
    elif isinstance(body.get("message"), str) and body["message"]:
        message = str(body["message"])
    elif http_status == 429:
        message = "Rate limit exceeded (HTTP 429). Please retry shortly."
    else:
        message = f"HDM.TAX request failed with HTTP status {http_status}."

    if validation_errors:
        flat = [f"{k}: {'; '.join(v)}" for k, v in validation_errors.items()]
        message = f"{message} ({' | '.join(flat)})"
    return message


def _parse_optional_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        trimmed = value.strip()
        if not trimmed:
            return None
        try:
            return int(trimmed)
        except ValueError:
            return None
    return None


def parse_json_body(raw_body: str) -> Any:
    if not raw_body:
        return None
    try:
        return json.loads(raw_body)
    except (ValueError, TypeError):
        return None


def parse_receipt_response(
    http_status: int,
    body: Any,
    environment: HdmEnvironment,
    *,
    is_refund: bool,
    raw_body: str,
    secrets: Iterable[str] = (),
) -> ReceiptResponse:
    secret_tuple = tuple(secrets)
    if not isinstance(body, dict):
        is_ambiguous = http_status >= 500 or http_status == 0
        return ReceiptResponse(
            success=False,
            status=(
                ReceiptStatus.PENDING_CONFIRMATION
                if is_ambiguous
                else ReceiptStatus.FAILED
            ),
            pending_confirmation=is_ambiguous,
            error=redact_string(
                f"HDM.TAX returned a non-JSON response (HTTP {http_status}).",
                secret_tuple,
            ),
            http_status=http_status,
            network_error=is_ambiguous,
            retryable=is_ambiguous or http_status == 429,
            environment=environment,
            raw={"raw_body": redact_string(raw_body, secret_tuple)} if raw_body else {},
        )

    safe_body = redact_dict(body, secret_tuple)
    raw_data = safe_body.get("data")
    data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else {}

    raw_success = http_status == 200 and safe_body.get("success") is True
    is_server_error = http_status >= 500
    auto_retry = bool(safe_body.get("auto_retry"))
    pending_flag = bool(safe_body.get("pending_confirmation")) or (
        is_server_error and not raw_success
    )

    api_status = safe_body.get("status") if isinstance(safe_body.get("status"), str) else None
    status = _resolve_receipt_status(
        api_status,
        success=raw_success,
        pending_confirmation=pending_flag,
        auto_retry=auto_retry,
        is_refund=is_refund,
    )
    success = raw_success and status in (ReceiptStatus.CONFIRMED, ReceiptStatus.REFUNDED)

    hdm_id = _parse_optional_int(safe_body.get("hdm_id"))

    receipt_num_raw = safe_body.get("receipt_number")
    if receipt_num_raw is None:
        receipt_num_raw = data.get("receiptId")
    receipt_number = (
        str(receipt_num_raw)
        if receipt_num_raw is not None and str(receipt_num_raw) != ""
        else None
    )

    raw_error_code = safe_body.get("error_code")
    error_code = str(raw_error_code) if raw_error_code is not None else None
    error_name = (
        str(safe_body["error_name"])
        if isinstance(safe_body.get("error_name"), str)
        else None
    )
    validation_errors = _extract_validation_errors(safe_body)
    error = None if success else _extract_error_message(safe_body, http_status, validation_errors)
    retry_count = _parse_optional_int(safe_body.get("retry_count")) or 0

    return ReceiptResponse(
        success=success,
        status=status,
        hdm_id=hdm_id,
        receipt_number=receipt_number,
        fiscal_code=str(data["fiscal"]) if data.get("fiscal") else None,
        crn=str(data["crn"]) if data.get("crn") else None,
        sn=str(data["sn"]) if data.get("sn") else None,
        qr=str(data["qr"]) if data.get("qr") else None,
        pdf_url=str(safe_body["pdf_url"]) if safe_body.get("pdf_url") else None,
        receipt_date=str(safe_body["receipt_date"]) if safe_body.get("receipt_date") else None,
        pending_confirmation=pending_flag or status is ReceiptStatus.PENDING_CONFIRMATION,
        auto_retry=auto_retry,
        retry_count=retry_count,
        error=error,
        error_code=error_code,
        error_name=error_name,
        error_description=describe_error_code(error_code),
        validation_errors=validation_errors,
        http_status=http_status,
        network_error=is_server_error,
        retryable=(
            is_server_error
            or auto_retry
            or http_status == 429
            or is_retryable_error_code(error_code)
        ),
        environment=environment,
        raw=safe_body,
    )


def make_network_error_response(
    exc: Exception,
    environment: HdmEnvironment,
    secrets: Iterable[str] = (),
) -> ReceiptResponse:
    return ReceiptResponse(
        success=False,
        status=ReceiptStatus.PENDING_CONFIRMATION,
        pending_confirmation=True,
        error=redact_string(str(exc), secrets),
        http_status=0,
        network_error=True,
        retryable=True,
        environment=environment,
        raw={},
    )
