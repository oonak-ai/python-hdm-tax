"""SRC-compliant field sanitization, validation, and exact line-pricing helpers."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .errors import HdmTaxError
from .types import ExactLinePricing

MAX_SRC_TEXT_LENGTH = 50
MAX_UNIQUE_CODE_LENGTH = 30
MIN_EMARK_LENGTH = 29
MAX_EMARK_LENGTH = 128

_HTML_TAG_RE = re.compile(r"<[^>]*>")
_WHITESPACE_RE = re.compile(r"\s+", re.UNICODE)
_NON_ADG_RE = re.compile(r"[^0-9.]")
_UNIQUE_CODE_RE = re.compile(r"^[A-Za-z0-9]{1,30}$")
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]")
_PARTNER_TIN_RE = re.compile(r"^\d{8}$")


def _to_finite_decimal(value: int | float | str | Decimal) -> Decimal:
    if isinstance(value, bool):
        raise HdmTaxError.validation("Amount/quantity must be a finite number.")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, int):
        dec = Decimal(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise HdmTaxError.validation("Amount/quantity must be a finite number.")
        dec = Decimal(str(value))
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise HdmTaxError.validation("Amount/quantity must be a finite number.")
        try:
            dec = Decimal(stripped)
        except InvalidOperation as exc:
            raise HdmTaxError.validation("Amount/quantity must be a finite number.") from exc
    else:
        raise HdmTaxError.validation("Amount/quantity must be a finite number.")

    if not dec.is_finite():
        raise HdmTaxError.validation("Amount/quantity must be a finite number.")
    return dec


def _round_half_up(value: int | float | str | Decimal, decimals: int) -> float:
    dec = _to_finite_decimal(value)
    quant = Decimal("1") if decimals <= 0 else Decimal(f"1.{'0' * decimals}")
    rounded = dec.quantize(quant, rounding=ROUND_HALF_UP)
    result = float(rounded)
    return 0.0 if result == 0 else result


def round_money(amount: int | float | str | Decimal) -> float:
    """Round a monetary amount to at most 2 decimal places (half-up)."""
    return _round_half_up(amount, 2)


def round_quantity(quantity: int | float | str | Decimal) -> float:
    """Round a quantity to at most 3 decimal places (half-up)."""
    return _round_half_up(quantity, 3)


def sanitize_text(text: str, fallback: str = "") -> str:
    """Sanitize an SRC text field (goodCode, goodName, unit) to max 50 UTF-8 characters."""
    stripped = _HTML_TAG_RE.sub("", text)
    clean = _WHITESPACE_RE.sub(" ", stripped).strip()
    if not clean:
        clean = fallback
    return clean[:MAX_SRC_TEXT_LENGTH]


def sanitize_adg_code(adg_code: str) -> str:
    """Sanitize an ADG (ԱՏԳ) classifier code (digits and dots only, trimmed)."""
    return _NON_ADG_RE.sub("", adg_code.strip()).strip(".")


def validate_unique_code(unique_code: str) -> str:
    """Validate a uniqueCode: strictly ASCII alphanumeric, 1-30 chars."""
    trimmed = unique_code.strip()
    if not trimmed:
        raise HdmTaxError.validation("The uniqueCode field is required and cannot be empty.")
    if not _UNIQUE_CODE_RE.match(trimmed):
        raise HdmTaxError.validation(
            "The uniqueCode must contain only ASCII letters and digits "
            "and be at most 30 characters long."
        )
    return trimmed


def make_unique_code(raw: str) -> str:
    """Derive a valid alphanumeric uniqueCode (max 30 chars) from an arbitrary string."""
    result = _NON_ALNUM_RE.sub("", raw)[:MAX_UNIQUE_CODE_LENGTH]
    if not result:
        raise HdmTaxError.validation(
            "Cannot derive a valid alphanumeric uniqueCode from an empty input."
        )
    return result


def validate_partner_tin(partner_tin: str | None) -> str | None:
    """Validate an optional Armenian B2B buyer TIN (exact 8 digits when present)."""
    if partner_tin is None:
        return None
    trimmed = partner_tin.strip()
    if not trimmed:
        return None
    if not _PARTNER_TIN_RE.match(trimmed):
        raise HdmTaxError.validation("The partnerTin (buyer TIN) must be exactly 8 digits.")
    return trimmed


def validate_emarks(emarks: Iterable[str] = ()) -> list[str]:
    """Validate and deduplicate eMark codes (each must be 29-128 UTF-8 bytes)."""
    seen: set[str] = set()
    valid: list[str] = []
    for raw_code in emarks:
        code = str(raw_code).strip()
        if not code:
            continue
        byte_len = len(code.encode("utf-8"))
        if byte_len < MIN_EMARK_LENGTH or byte_len > MAX_EMARK_LENGTH:
            raise HdmTaxError.validation(
                f"Each eMark code must be between {MIN_EMARK_LENGTH} and "
                f"{MAX_EMARK_LENGTH} characters long (got {byte_len})."
            )
        if code not in seen:
            seen.add(code)
            valid.append(code)
    return valid


def calculate_exact_line_pricing(
    quantity: int | float | Decimal,
    gross_total: int | float | Decimal,
    target_total: int | float | Decimal,
) -> ExactLinePricing:
    """Calculate SRC-exact unit price and optional fixed line discount (type 4).

    Guarantees: ``round_money(price * quantity) - (discount or 0) == round_money(target_total)``.
    """
    qty = round_quantity(quantity)
    gross_base = round_money(gross_total)
    target = round_money(target_total)

    if qty <= 0:
        raise HdmTaxError.validation("Quantity must be greater than zero.")
    if target <= 0:
        raise HdmTaxError.validation("Target line total must be greater than zero.")

    has_discount = gross_base > target + 0.001
    base_total = gross_base if has_discount else target

    unit_price = round_money(base_total / qty)
    computed_gross = round_money(unit_price * qty)

    if computed_gross + 0.001 < target:
        unit_price = round_money(math.ceil((target / qty) * 100) / 100)
        computed_gross = round_money(unit_price * qty)

    if unit_price <= 0:
        unit_price = 0.01
        computed_gross = round_money(unit_price * qty)

    diff = round_money(computed_gross - target)
    if diff > 0:
        return ExactLinePricing(price=unit_price, discount=diff, discount_type=4)

    return ExactLinePricing(price=unit_price, discount=None, discount_type=None)
