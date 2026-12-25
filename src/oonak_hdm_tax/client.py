"""Synchronous and asynchronous HTTP clients for the HDM.TAX fiscal receipt API."""

from __future__ import annotations

from typing import Any

import httpx

from ._serialization import (
    DEFAULT_BASE_URL,
    assert_valid_base_url,
    build_endpoint_url,
    build_headers,
    make_network_error_response,
    normalize_environment,
    normalize_idempotency_key,
    normalize_language,
    parse_json_body,
    parse_receipt_response,
    require_token,
    serialize_receipt_request,
    serialize_refund_request,
)
from .errors import HdmTaxError
from .redactor import REDACTED_PLACEHOLDER, redact_string
from .types import (
    ConnectionResult,
    HdmEnvironment,
    HdmEnvironmentLiteral,
    HdmLanguage,
    HdmLanguageLiteral,
    HdmTokens,
    ReceiptRequest,
    ReceiptResponse,
    RefundRequest,
)


def _clamp_timeout(timeout_seconds: float) -> float:
    return max(1.0, min(120.0, float(timeout_seconds)))


class _BaseHdmTaxClient:
    """Shared immutable configuration state for sync and async HDM.TAX clients."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        environment: HdmEnvironment | HdmEnvironmentLiteral = HdmEnvironment.SANDBOX,
        tokens: HdmTokens | None = None,
        sandbox_token: str = "",
        live_token: str = "",
        language: HdmLanguage | HdmLanguageLiteral = HdmLanguage.HY,
        timeout: float = 30.0,
        allow_insecure_http: bool = False,
    ) -> None:
        self._base_url = base_url.strip(" ").rstrip("/")
        self._environment = normalize_environment(environment)
        if tokens is not None:
            sb = tokens.sandbox.strip(" ")
            lv = tokens.live.strip(" ")
        else:
            sb = sandbox_token.strip(" ")
            lv = live_token.strip(" ")
        self._tokens = HdmTokens(sandbox=sb, live=lv)
        self._default_language = normalize_language(language) or HdmLanguage.HY
        self._timeout = _clamp_timeout(timeout)
        self._allow_insecure_http = bool(allow_insecure_http)

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def environment(self) -> HdmEnvironment:
        return self._environment

    @property
    def default_language(self) -> HdmLanguage:
        return self._default_language

    @property
    def timeout(self) -> float:
        return self._timeout

    def _all_tokens(self) -> tuple[str, ...]:
        return tuple(t for t in (self._tokens.sandbox, self._tokens.live) if t)

    def _token_for(self, env: HdmEnvironment) -> str:
        return self._tokens.live if env is HdmEnvironment.LIVE else self._tokens.sandbox

    def endpoint_url(
        self,
        path: str,
        environment: HdmEnvironment | HdmEnvironmentLiteral | None = None,
    ) -> str:
        env = normalize_environment(environment) if environment is not None else self._environment
        return build_endpoint_url(
            self._base_url,
            path,
            env,
            allow_insecure_http=self._allow_insecure_http,
            secrets=self._all_tokens(),
        )

    def _interpret_connection_response(
        self,
        status: int,
        raw_body: str,
        env: HdmEnvironment,
    ) -> ConnectionResult:
        secrets = self._all_tokens()
        decoded = parse_json_body(raw_body)
        body = decoded if isinstance(decoded, dict) else None
        api_error = (
            redact_string(body["error"], secrets)
            if body is not None and isinstance(body.get("error"), str) and body["error"]
            else ""
        )

        if status == 404 and body is not None and "success" in body:
            label = "LIVE" if env is HdmEnvironment.LIVE else "SANDBOX"
            return ConnectionResult(
                ok=True,
                http_status=status,
                message=f"Connected successfully to HDM.TAX ({label} register verified).",
                environment=env,
            )

        if status in (401, 403):
            return ConnectionResult(
                ok=False,
                http_status=status,
                message=api_error or "Authentication rejected by HDM.TAX.",
                environment=env,
            )

        return ConnectionResult(
            ok=False,
            http_status=status,
            message=(
                f"Unexpected response (HTTP {status}) from {self._base_url}. "
                "Verify the API base URL."
            ),
            environment=env,
        )

    def __repr__(self) -> str:
        sb = REDACTED_PLACEHOLDER if self._tokens.sandbox else ""
        lv = REDACTED_PLACEHOLDER if self._tokens.live else ""
        return (
            f"{self.__class__.__name__}("
            f"base_url={self._base_url!r}, "
            f"environment={self._environment.value!r}, "
            f"sandbox_token={sb!r}, "
            f"live_token={lv!r}, "
            f"language={self._default_language.value!r}, "
            f"timeout={self._timeout!r})"
        )


class HdmTaxClient(_BaseHdmTaxClient):
    """Synchronous HDM.TAX API client (ideal for Django, Flask, Celery, CLI scripts)."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        environment: HdmEnvironment | HdmEnvironmentLiteral = HdmEnvironment.SANDBOX,
        tokens: HdmTokens | None = None,
        sandbox_token: str = "",
        live_token: str = "",
        language: HdmLanguage | HdmLanguageLiteral = HdmLanguage.HY,
        timeout: float = 30.0,
        allow_insecure_http: bool = False,
        http_client: httpx.Client | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            environment=environment,
            tokens=tokens,
            sandbox_token=sandbox_token,
            live_token=live_token,
            language=language,
            timeout=timeout,
            allow_insecure_http=allow_insecure_http,
        )
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=self._timeout,
            verify=True,
            follow_redirects=False,
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> HdmTaxClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def for_environment(
        self,
        environment: HdmEnvironment | HdmEnvironmentLiteral,
    ) -> HdmTaxClient:
        """Return a new client scoped to `sandbox` or `live` sharing the HTTP pool."""
        return HdmTaxClient(
            base_url=self._base_url,
            environment=normalize_environment(environment),
            tokens=self._tokens,
            language=self._default_language,
            timeout=self._timeout,
            allow_insecure_http=self._allow_insecure_http,
            http_client=self._client,
        )

    def print_receipt(self, request: ReceiptRequest) -> ReceiptResponse:
        """Print a fiscal receipt via `POST /api/{sandbox/}hdm/print`."""
        language = normalize_language(request.language) or self._default_language
        idempotency_key = normalize_idempotency_key(request.idempotency_key)
        payload = serialize_receipt_request(request)
        return self._send(
            "POST", "print", payload, language, is_refund=False, idempotency_key=idempotency_key
        )

    def refund(self, request: RefundRequest) -> ReceiptResponse:
        """Issue a full or partial fiscal refund via `POST /api/{sandbox/}hdm/refund`."""
        language = normalize_language(request.language) or self._default_language
        idempotency_key = normalize_idempotency_key(request.idempotency_key)
        payload = serialize_refund_request(request)
        return self._send(
            "POST", "refund", payload, language, is_refund=True, idempotency_key=idempotency_key
        )

    def get(self, hdm_id: int) -> ReceiptResponse:
        """Fetch an existing receipt by HDM.TAX ID via `GET /api/{sandbox/}hdm/{id}`."""
        if isinstance(hdm_id, bool) or not isinstance(hdm_id, int) or hdm_id <= 0:
            raise HdmTaxError.validation("The HDM receipt ID must be a positive integer.")
        return self._send("GET", str(hdm_id), None, None, is_refund=False)

    def test_connection(
        self,
        environment: HdmEnvironment | HdmEnvironmentLiteral | None = None,
    ) -> ConnectionResult:
        """Non-destructive auth & connectivity check via `GET /api/{sandbox/}hdm/0`."""
        env = normalize_environment(environment) if environment is not None else self._environment
        secrets = self._all_tokens()
        try:
            assert_valid_base_url(
                self._base_url,
                env,
                allow_insecure_http=self._allow_insecure_http,
                secrets=secrets,
            )
            token = require_token(self._token_for(env), env, secrets)
            url = self.endpoint_url("0", env)
        except HdmTaxError as exc:
            return ConnectionResult(ok=False, http_status=0, message=str(exc), environment=env)

        try:
            resp = self._client.get(
                url,
                headers=build_headers(token, None, has_json_body=False),
                timeout=self._timeout,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            return ConnectionResult(
                ok=False,
                http_status=0,
                message=f"Connection failed: {redact_string(str(exc), secrets)}",
                environment=env,
            )

        return self._interpret_connection_response(resp.status_code, resp.text, env)

    def _send(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
        language: HdmLanguage | None,
        *,
        is_refund: bool,
        idempotency_key: str | None = None,
    ) -> ReceiptResponse:
        secrets = self._all_tokens()
        assert_valid_base_url(
            self._base_url,
            self._environment,
            allow_insecure_http=self._allow_insecure_http,
            secrets=secrets,
        )
        token = require_token(self._token_for(self._environment), self._environment, secrets)
        url = self.endpoint_url(path, self._environment)

        try:
            resp = self._client.request(
                method,
                url,
                headers=build_headers(
                    token,
                    language,
                    has_json_body=(method == "POST"),
                    idempotency_key=idempotency_key,
                ),
                json=(payload if payload is not None else {}) if method == "POST" else None,
                timeout=self._timeout,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            return make_network_error_response(exc, self._environment, secrets)

        raw_body = resp.text
        return parse_receipt_response(
            resp.status_code,
            parse_json_body(raw_body),
            self._environment,
            is_refund=is_refund,
            raw_body=raw_body,
            secrets=secrets,
        )


class AsyncHdmTaxClient(_BaseHdmTaxClient):
    """Asynchronous HDM.TAX API client (ideal for FastAPI, Starlette, aiohttp/asyncio)."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        environment: HdmEnvironment | HdmEnvironmentLiteral = HdmEnvironment.SANDBOX,
        tokens: HdmTokens | None = None,
        sandbox_token: str = "",
        live_token: str = "",
        language: HdmLanguage | HdmLanguageLiteral = HdmLanguage.HY,
        timeout: float = 30.0,
        allow_insecure_http: bool = False,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            base_url=base_url,
            environment=environment,
            tokens=tokens,
            sandbox_token=sandbox_token,
            live_token=live_token,
            language=language,
            timeout=timeout,
            allow_insecure_http=allow_insecure_http,
        )
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            timeout=self._timeout,
            verify=True,
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> AsyncHdmTaxClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    def for_environment(
        self,
        environment: HdmEnvironment | HdmEnvironmentLiteral,
    ) -> AsyncHdmTaxClient:
        """Return a new async client scoped to `sandbox` or `live` sharing the HTTP pool."""
        return AsyncHdmTaxClient(
            base_url=self._base_url,
            environment=normalize_environment(environment),
            tokens=self._tokens,
            language=self._default_language,
            timeout=self._timeout,
            allow_insecure_http=self._allow_insecure_http,
            http_client=self._client,
        )

    async def print_receipt(self, request: ReceiptRequest) -> ReceiptResponse:
        """Print a fiscal receipt via `POST /api/{sandbox/}hdm/print`."""
        language = normalize_language(request.language) or self._default_language
        idempotency_key = normalize_idempotency_key(request.idempotency_key)
        payload = serialize_receipt_request(request)
        return await self._send(
            "POST", "print", payload, language, is_refund=False, idempotency_key=idempotency_key
        )

    async def refund(self, request: RefundRequest) -> ReceiptResponse:
        """Issue a full or partial fiscal refund via `POST /api/{sandbox/}hdm/refund`."""
        language = normalize_language(request.language) or self._default_language
        idempotency_key = normalize_idempotency_key(request.idempotency_key)
        payload = serialize_refund_request(request)
        return await self._send(
            "POST", "refund", payload, language, is_refund=True, idempotency_key=idempotency_key
        )

    async def get(self, hdm_id: int) -> ReceiptResponse:
        """Fetch an existing receipt by HDM.TAX ID via `GET /api/{sandbox/}hdm/{id}`."""
        if isinstance(hdm_id, bool) or not isinstance(hdm_id, int) or hdm_id <= 0:
            raise HdmTaxError.validation("The HDM receipt ID must be a positive integer.")
        return await self._send("GET", str(hdm_id), None, None, is_refund=False)

    async def test_connection(
        self,
        environment: HdmEnvironment | HdmEnvironmentLiteral | None = None,
    ) -> ConnectionResult:
        """Non-destructive auth & connectivity check via `GET /api/{sandbox/}hdm/0`."""
        env = normalize_environment(environment) if environment is not None else self._environment
        secrets = self._all_tokens()
        try:
            assert_valid_base_url(
                self._base_url,
                env,
                allow_insecure_http=self._allow_insecure_http,
                secrets=secrets,
            )
            token = require_token(self._token_for(env), env, secrets)
            url = self.endpoint_url("0", env)
        except HdmTaxError as exc:
            return ConnectionResult(ok=False, http_status=0, message=str(exc), environment=env)

        try:
            resp = await self._client.get(
                url,
                headers=build_headers(token, None, has_json_body=False),
                timeout=self._timeout,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            return ConnectionResult(
                ok=False,
                http_status=0,
                message=f"Connection failed: {redact_string(str(exc), secrets)}",
                environment=env,
            )

        return self._interpret_connection_response(resp.status_code, resp.text, env)

    async def _send(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
        language: HdmLanguage | None,
        *,
        is_refund: bool,
        idempotency_key: str | None = None,
    ) -> ReceiptResponse:
        secrets = self._all_tokens()
        assert_valid_base_url(
            self._base_url,
            self._environment,
            allow_insecure_http=self._allow_insecure_http,
            secrets=secrets,
        )
        token = require_token(self._token_for(self._environment), self._environment, secrets)
        url = self.endpoint_url(path, self._environment)

        try:
            resp = await self._client.request(
                method,
                url,
                headers=build_headers(
                    token,
                    language,
                    has_json_body=(method == "POST"),
                    idempotency_key=idempotency_key,
                ),
                json=(payload if payload is not None else {}) if method == "POST" else None,
                timeout=self._timeout,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            return make_network_error_response(exc, self._environment, secrets)

        raw_body = resp.text
        return parse_receipt_response(
            resp.status_code,
            parse_json_body(raw_body),
            self._environment,
            is_refund=is_refund,
            raw_body=raw_body,
            secrets=secrets,
        )
