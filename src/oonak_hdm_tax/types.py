"""Typed enums and immutable data models for the HDM.TAX Python SDK."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal

HdmEnvironmentLiteral = Literal["sandbox", "live"]
HdmLanguageLiteral = Literal["hy", "en", "ru"]
ReceiptStatusLiteral = Literal["confirmed", "pending_confirmation", "failed", "refunded"]


class HdmEnvironment(str, Enum):
    """HDM.TAX API environment."""

    SANDBOX = "sandbox"
    LIVE = "live"


class HdmLanguage(str, Enum):
    """Supported HDM.TAX `X-Language` header values."""

    HY = "hy"
    EN = "en"
    RU = "ru"


class ReceiptStatus(str, Enum):
    """Normalized lifecycle status of a fiscal receipt or refund."""

    CONFIRMED = "confirmed"
    PENDING_CONFIRMATION = "pending_confirmation"
    FAILED = "failed"
    REFUNDED = "refunded"


@dataclass(frozen=True)
class HdmTokens:
    """API tokens indexed by HDM.TAX environment (redacted in repr)."""

    sandbox: str = ""
    live: str = ""

    def __repr__(self) -> str:
        sb = "[REDACTED]" if self.sandbox.strip() else ""
        lv = "[REDACTED]" if self.live.strip() else ""
        return f"HdmTokens(sandbox={sb!r}, live={lv!r})"


@dataclass(frozen=True)
class ReceiptItem:
    """Single fiscal receipt line item."""

    adg_code: str
    good_code: str
    good_name: str
    quantity: float
    price: float
    unit: str = "հատ"
    dep: int = 1
    discount: float | None = None
    discount_type: int | None = None
    additional_discount: float | None = None
    additional_discount_type: int | None = None
    emarks: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReceiptRequest:
    """Request payload for printing an HDM.TAX fiscal receipt."""

    unique_code: str = ""
    items: tuple[ReceiptItem, ...] = ()
    cash_amount: float = 0.0
    card_amount: float = 0.0
    pre_payment_amount: float = 0.0
    partial_amount: float = 0.0
    partner_tin: str | None = None
    language: HdmLanguage | HdmLanguageLiteral | None = None
    cashier_id: int = 1
    mode: int = 2
    additional_discount: float | None = None
    additional_discount_type: int | None = None
    emarks: tuple[str, ...] = ()
    idempotency_key: str | None = None


@dataclass(frozen=True)
class RefundItem:
    """Single item to return on a fiscal refund request."""

    receipt_product_id: int
    quantity: float


@dataclass(frozen=True)
class RefundRequest:
    """Request payload for refunding a previously printed fiscal receipt."""

    receipt_id: int | str
    return_item_list: tuple[RefundItem, ...]
    unique_code: str = ""
    cash_amount_for_return: float = 0.0
    card_amount_for_return: float = 0.0
    pre_payment_amount_for_return: float = 0.0
    emarks: tuple[str, ...] = ()
    language: HdmLanguage | HdmLanguageLiteral | None = None
    idempotency_key: str | None = None


@dataclass(frozen=True)
class ReceiptResponse:
    """Normalized HDM.TAX response for print, refund, and get operations."""

    success: bool
    status: ReceiptStatus
    hdm_id: int | None = None
    receipt_number: str | None = None
    fiscal_code: str | None = None
    crn: str | None = None
    sn: str | None = None
    qr: str | None = None
    pdf_url: str | None = None
    receipt_date: str | None = None
    pending_confirmation: bool = False
    auto_retry: bool = False
    retry_count: int = 0
    error: str | None = None
    error_code: str | None = None
    error_name: str | None = None
    error_description: str | None = None
    validation_errors: dict[str, list[str]] = field(default_factory=dict)
    http_status: int = 0
    network_error: bool = False
    retryable: bool = False
    environment: HdmEnvironment = HdmEnvironment.SANDBOX
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ConnectionResult:
    """Result of a non-destructive HDM.TAX credential & connectivity check."""

    ok: bool
    http_status: int
    message: str
    environment: HdmEnvironment


@dataclass(frozen=True)
class ExactLinePricing:
    """SRC-exact unit price and optional fixed line discount (type 4)."""

    price: float
    discount: float | None
    discount_type: int | None
