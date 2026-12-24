"""In-memory fake HDM.TAX client for unit-testing applications without network I/O."""

from __future__ import annotations

from collections import deque

from ._serialization import (
    normalize_environment,
    normalize_language,
    serialize_receipt_request,
    serialize_refund_request,
)
from .errors import HdmTaxError
from .types import (
    ConnectionResult,
    HdmEnvironment,
    HdmEnvironmentLiteral,
    ReceiptRequest,
    ReceiptResponse,
    ReceiptStatus,
    RefundRequest,
)


class FakeHdmTaxClient:
    """Drop-in test double matching `HdmTaxClient` with full SRC payload validation."""

    def __init__(
        self,
        environment: HdmEnvironment | HdmEnvironmentLiteral = HdmEnvironment.SANDBOX,
    ) -> None:
        self.environment = normalize_environment(environment)
        self.printed_requests: list[ReceiptRequest] = []
        self.refund_requests: list[RefundRequest] = []
        self.fetched_ids: list[int] = []
        self._queued_responses: deque[ReceiptResponse] = deque()
        self._next_id = 1000
        self._stored: dict[int, ReceiptResponse] = {}

    def close(self) -> None:
        """No-op close for drop-in parity with `HdmTaxClient`."""

    def __enter__(self) -> FakeHdmTaxClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def for_environment(
        self,
        environment: HdmEnvironment | HdmEnvironmentLiteral,
    ) -> FakeHdmTaxClient:
        """Return a view of this fake targeting `environment` while sharing recorded state."""
        derived = FakeHdmTaxClient(environment=environment)
        derived.printed_requests = self.printed_requests
        derived.refund_requests = self.refund_requests
        derived.fetched_ids = self.fetched_ids
        derived._queued_responses = self._queued_responses
        derived._stored = self._stored
        derived._next_id = self._next_id
        return derived

    def queue_response(self, response: ReceiptResponse) -> None:
        """Enqueue a custom response to be returned by the next print/refund/get call."""
        self._queued_responses.append(response)

    def print_receipt(self, request: ReceiptRequest) -> ReceiptResponse:
        normalize_language(request.language)
        serialize_receipt_request(request)
        self.printed_requests.append(request)
        if self._queued_responses:
            return self._queued_responses.popleft()

        hdm_id = self._next_id
        self._next_id += 1
        response = ReceiptResponse(
            success=True,
            status=ReceiptStatus.CONFIRMED,
            hdm_id=hdm_id,
            receipt_number=f"FAKE-{hdm_id}",
            fiscal_code=f"FISC{hdm_id}",
            crn="00000001",
            sn="SANDBOX001",
            qr=f"https://hdm.tax/qr/FAKE-{hdm_id}",
            pdf_url=f"https://hdm.tax/receipts/FAKE-{hdm_id}.pdf",
            http_status=200,
            environment=self.environment,
        )
        self._stored[hdm_id] = response
        return response

    def refund(self, request: RefundRequest) -> ReceiptResponse:
        normalize_language(request.language)
        serialize_refund_request(request)
        self.refund_requests.append(request)
        if self._queued_responses:
            return self._queued_responses.popleft()

        hdm_id = self._next_id
        self._next_id += 1
        response = ReceiptResponse(
            success=True,
            status=ReceiptStatus.REFUNDED,
            hdm_id=hdm_id,
            receipt_number=f"REFUND-{hdm_id}",
            fiscal_code=f"RFSC{hdm_id}",
            crn="00000001",
            sn="SANDBOX001",
            http_status=200,
            environment=self.environment,
        )
        self._stored[hdm_id] = response
        return response

    def get(self, hdm_id: int) -> ReceiptResponse:
        if isinstance(hdm_id, bool) or not isinstance(hdm_id, int) or hdm_id <= 0:
            raise HdmTaxError.validation("The HDM receipt ID must be a positive integer.")
        self.fetched_ids.append(hdm_id)
        if self._queued_responses:
            return self._queued_responses.popleft()
        if hdm_id in self._stored:
            return self._stored[hdm_id]
        return ReceiptResponse(
            success=False,
            status=ReceiptStatus.FAILED,
            error="Receipt not found.",
            http_status=404,
            environment=self.environment,
        )

    def test_connection(
        self,
        environment: HdmEnvironment | HdmEnvironmentLiteral | None = None,
    ) -> ConnectionResult:
        env = normalize_environment(environment) if environment is not None else self.environment
        return ConnectionResult(
            ok=True,
            http_status=404,
            message=f"Fake HDM.TAX connection OK ({env.value}).",
            environment=env,
        )
