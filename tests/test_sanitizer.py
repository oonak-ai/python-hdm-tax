"""Tests for SRC sanitizer, validation, and exact line-pricing helpers."""

from __future__ import annotations

import math

import pytest

from oonak_hdm_tax import (
    HdmTaxValidationError,
    calculate_exact_line_pricing,
    make_unique_code,
    round_money,
    round_quantity,
    sanitize_adg_code,
    sanitize_text,
    validate_emarks,
    validate_partner_tin,
    validate_unique_code,
)


def test_round_money_and_quantity_half_up() -> None:
    assert round_money(10.005) == 10.01
    assert round_money("19.995") == 20.0
    assert round_money(-0.0) == 0.0
    assert round_quantity(1.2345) == 1.235
    assert round_quantity("0.3334") == 0.333

    with pytest.raises(HdmTaxValidationError):
        round_money(math.nan)
    with pytest.raises(HdmTaxValidationError):
        round_money(math.inf)
    with pytest.raises(HdmTaxValidationError):
        round_money(True)  # type: ignore[arg-type]


def test_sanitize_text_strips_html_and_truncates_utf8() -> None:
    assert sanitize_text("<b>Կոշիկ   սև</b>") == "Կոշիկ սև"
    assert sanitize_text("   ", fallback="Item") == "Item"
    long_armenian = "Ա" * 80
    assert len(sanitize_text(long_armenian)) == 50


def test_sanitize_adg_code() -> None:
    assert sanitize_adg_code(" .6205.20-ab. ") == "6205.20"
    assert sanitize_adg_code("abc") == ""


def test_unique_code_validation_and_derivation() -> None:
    assert validate_unique_code("ORD202600042") == "ORD202600042"
    assert make_unique_code("ORD-2026/00042_abc!") == "ORD202600042abc"
    assert len(make_unique_code("A" * 50)) == 30

    with pytest.raises(HdmTaxValidationError):
        validate_unique_code("")
    with pytest.raises(HdmTaxValidationError):
        validate_unique_code("ORD-123")
    with pytest.raises(HdmTaxValidationError):
        validate_unique_code("A" * 31)
    with pytest.raises(HdmTaxValidationError):
        make_unique_code("---!!!")


def test_validate_partner_tin() -> None:
    assert validate_partner_tin(None) is None
    assert validate_partner_tin("   ") is None
    assert validate_partner_tin("01234567") == "01234567"

    with pytest.raises(HdmTaxValidationError):
        validate_partner_tin("1234567")
    with pytest.raises(HdmTaxValidationError):
        validate_partner_tin("1234567A")


def test_validate_emarks() -> None:
    valid_code = "0104606203099999215abcde93xyz"
    assert len(valid_code) == 29
    assert validate_emarks([valid_code, f"  {valid_code}  ", ""]) == [valid_code]

    with pytest.raises(HdmTaxValidationError):
        validate_emarks(["too-short"])
    with pytest.raises(HdmTaxValidationError):
        validate_emarks(["x" * 129])


def test_calculate_exact_line_pricing() -> None:
    # 3 items totaling 100 AMD -> unit 33.34 * 3 = 100.02, discount = 0.02 (type 4)
    pricing = calculate_exact_line_pricing(3, 100, 100)
    assert pricing.price == 33.34
    assert pricing.discount == 0.02
    assert pricing.discount_type == 4
    assert round_money(round_money(pricing.price * 3) - (pricing.discount or 0)) == 100.0

    # Exact unit price with no discount
    exact = calculate_exact_line_pricing(2, 5000, 5000)
    assert exact.price == 2500.0
    assert exact.discount is None
    assert exact.discount_type is None

    # Gross > target yields fixed discount
    discounted = calculate_exact_line_pricing(2, 10000, 8500)
    assert discounted.price == 5000.0
    assert discounted.discount == 1500.0
    assert discounted.discount_type == 4

    with pytest.raises(HdmTaxValidationError):
        calculate_exact_line_pricing(0, 100, 100)
    with pytest.raises(HdmTaxValidationError):
        calculate_exact_line_pricing(1, 100, 0)
