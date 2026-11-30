"""HTTP-адаптер банка А (`apps/mockbank`) по таблице маршрутов `apps/common/CONTRACTS.md`, раздел 5.

Каждый запрос несёт пропуск сессии, сквозной `X-Trace-Id`, канал и — на записях — `Idempotency-Key`.
Адаптер бросает только `BankError`: тело ошибки банка → `BankError.from_wire`; тайм-аут чтения →
`BANK_UNAVAILABLE`; тайм-аут записи → `STATUS_UNKNOWN` (документ мог создаться); нет связи → `BANK_UNAVAILABLE`.
Методов подписи здесь нет: они — в `bank_a_signing.py` и нужны только модулю подтверждения.
"""

from __future__ import annotations

import time
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

from apps.common.bank import (
    HEADER_AUTH,
    HEADER_CHANNEL,
    HEADER_IDEMPOTENCY,
    HEADER_TRACE,
    Account,
    Balance,
    BankError,
    BankErrorCode,
    ClientProfile,
    Counterparty,
    CounterpartyMatch,
    Direction,
    DocStatus,
    Document,
    DocumentDraftInput,
    FxRate,
    Invoice,
    InvoiceDirection,
    InvoiceStatus,
    Limits,
    Obligation,
    PaymentDraftInput,
    Precheck,
    Tariff,
    Transaction,
)

T = TypeVar("T")


class HttpBank:
    """Общая часть HTTP-адаптеров банка А: заголовки, тайм-ауты, разбор ошибок и списков."""

    name = "bank_a"
    wire_log: Any = None  # запись запросов и ответов хода (wire_log.py); подпись её не ведёт

    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        *,
        trace_id: str | None = None,
        channel: str = "agent",
        read_timeout_s: float = 5.0,
        write_timeout_s: float = 10.0,
        prefix: str = "/v1",
    ) -> None:
        self._client = client
        self._token = token
        self.trace_id = trace_id
        self.channel = channel
        self.read_timeout_s = read_timeout_s
        self.write_timeout_s = write_timeout_s
        self.prefix = prefix

    def _headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        headers = {HEADER_AUTH: f"Bearer {self._token}", HEADER_CHANNEL: self.channel}
        if self.trace_id:
            headers[HEADER_TRACE] = self.trace_id
        if idempotency_key is not None:
            headers[HEADER_IDEMPOTENCY] = idempotency_key
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        idempotency_key: str | None = None,
    ) -> Any:
        write = method != "GET"
        timeout = self.write_timeout_s if write else self.read_timeout_s
        clean = {k: _param(v) for k, v in (params or {}).items() if v is not None}
        url, query, body = self._outgoing(path, clean or None, json)
        started = time.perf_counter()
        try:
            resp = await self._client.request(
                method,
                url,
                params=query,
                json=body,
                headers=self._headers(idempotency_key),
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            self._record(method, url, query, body, None, started)
            code = BankErrorCode.STATUS_UNKNOWN if write else BankErrorCode.BANK_UNAVAILABLE
            details = {"idempotency_key": idempotency_key} if idempotency_key else {}
            raise BankError(code, "Банк не ответил вовремя", details=details) from exc
        except httpx.HTTPError as exc:
            self._record(method, url, query, body, None, started)
            raise BankError(BankErrorCode.BANK_UNAVAILABLE, "Нет связи с банком") from exc
        self._record(method, url, query, body, resp, started)
        if resp.status_code >= 400:
            try:
                payload = resp.json()
            except ValueError:
                payload = None
            error = self._error_body(payload)
            if resp.status_code in (502, 503) and error is None:
                raise BankError(BankErrorCode.BANK_UNAVAILABLE, "Банк недоступен")
            if resp.status_code == 504 and error is None:
                code = BankErrorCode.STATUS_UNKNOWN if write else BankErrorCode.BANK_UNAVAILABLE
                raise BankError(code, "Банк не ответил вовремя")
            raise BankError.from_wire(error)  # не ошибка этого банка — «ответ не по контракту»
        if resp.status_code == 204 or not resp.content:
            return None
        try:
            payload = resp.json()
        except ValueError as exc:
            raise BankError(BankErrorCode.BANK_UNAVAILABLE, "Ответ банка не по контракту") from exc
        return self._incoming(payload)

    def _record(self, method: str, url: str, params: Any, body: Any, resp: httpx.Response | None,
                started: float) -> None:  # fmt: skip
        """Что ушло в банк и что пришло — как есть, в формате этого банка. Заголовки не записываются."""
        if self.wire_log is None:
            return
        payload: Any = None
        if resp is not None and resp.content:
            try:
                payload = resp.json()
            except ValueError:
                payload = f"({resp.headers.get('content-type', 'файл')}, {len(resp.content)} байт)"
        status = resp.status_code if resp is not None else 0  # 0 — банк не ответил
        self.wire_log.add(self.trace_id, api=self.prefix, at=datetime.now(UTC), method=method, url=url, params=params,
                          request=body, status=status, response=payload,
                          ms=(time.perf_counter() - started) * 1000)  # fmt: skip

    # --- формат банка: три места, которыми один HTTP-адаптер отличается от другого (банк Б — bank_b.py) ---------
    def _outgoing(self, path: str, params: dict[str, Any] | None, json: Any) -> tuple[str, Any, Any]:
        """Что уходит в банк: адрес, параметры строки запроса, тело."""
        return self.prefix + path, params, json

    def _incoming(self, payload: Any) -> Any:
        """Тело успешного ответа банка → тело общего контракта."""
        return payload

    def _error_body(self, payload: Any) -> Any:
        """Тело ошибки банка → тело ошибки общего контракта; None — банк ответил не своей ошибкой."""
        return payload if isinstance(payload, dict) and "error" in payload else None

    @staticmethod
    def _one(model: type[T], payload: Any) -> T:
        try:
            return TypeAdapter(model).validate_python(payload)
        except ValidationError as exc:
            raise BankError(
                BankErrorCode.BANK_UNAVAILABLE, "Ответ банка не по контракту", details={"reason": "bad_body"}
            ) from exc

    @classmethod
    def _many(cls, model: type[T], payload: Any) -> list[T]:
        # пустое или чужое тело — не «у вас ничего нет», а ответ не по контракту: список обязан прийти
        items = payload.get("items") if isinstance(payload, dict) else payload
        return cls._one(list[model], items)  # type: ignore[valid-type]


def seg(value: Any) -> str:
    """Идентификатор — ровно один сегмент пути: «doc_x/sign?» не превратится в маршрут подписи (атака G12)."""
    return quote(str(value), safe="")


def _param(value: Any) -> Any:
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, date):
        return value.isoformat()
    if hasattr(value, "value"):
        return value.value
    return value


def _body(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


class BankAGateway(HttpBank):
    """`BankGateway` банка А: чтение и черновики по пропуску `access_token`."""

    async def get_profile(self) -> ClientProfile:
        return self._one(ClientProfile, await self._request("GET", "/client"))

    async def list_accounts(self) -> list[Account]:
        return self._many(Account, await self._request("GET", "/accounts"))

    async def get_balance(self, account_id: str) -> Balance:
        return self._one(Balance, await self._request("GET", f"/accounts/{seg(account_id)}/balance"))

    async def list_transactions(
        self,
        account_id: str,
        date_from: date,
        date_to: date,
        *,
        query: str | None = None,
        direction: Direction | None = None,
        counterparty_id: str | None = None,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
        limit: int = 200,
    ) -> list[Transaction]:
        params = {
            "date_from": date_from,
            "date_to": date_to,
            "q": query,
            "direction": direction,
            "counterparty_id": counterparty_id,
            "amount_min": amount_min,
            "amount_max": amount_max,
            "limit": limit,
        }
        payload = await self._request("GET", f"/accounts/{seg(account_id)}/transactions", params=params)
        return self._many(Transaction, payload)

    async def search_counterparties(self, query: str, limit: int = 5) -> list[CounterpartyMatch]:
        payload = await self._request("GET", "/counterparties", params={"q": query, "limit": limit})
        return self._many(CounterpartyMatch, payload)

    async def get_counterparty(self, counterparty_id: str) -> Counterparty:
        return self._one(Counterparty, await self._request("GET", f"/counterparties/{seg(counterparty_id)}"))

    async def list_invoices(
        self,
        direction: InvoiceDirection,
        *,
        status: InvoiceStatus | None = None,
        due_before: date | None = None,
        counterparty_id: str | None = None,
    ) -> list[Invoice]:
        params = {
            "direction": direction,
            "status": status,
            "due_before": due_before,
            "counterparty_id": counterparty_id,
        }
        return self._many(Invoice, await self._request("GET", "/invoices", params=params))

    async def flag_invoice(self, invoice_id: str, flag: str, *, idempotency_key: str) -> Invoice:
        payload = await self._request(
            "POST", f"/invoices/{seg(invoice_id)}/flags", json={"flag": flag}, idempotency_key=idempotency_key
        )
        return self._one(Invoice, payload)

    async def list_obligations(self, date_from: date, date_to: date) -> list[Obligation]:
        payload = await self._request("GET", "/obligations", params={"date_from": date_from, "date_to": date_to})
        return self._many(Obligation, payload)

    async def get_tariffs(self) -> list[Tariff]:
        return self._many(Tariff, await self._request("GET", "/tariffs"))

    async def get_limits(self, account_id: str) -> Limits:
        return self._one(Limits, await self._request("GET", "/limits", params={"account_id": account_id}))

    async def get_fx_rates(self) -> list[FxRate]:
        return self._many(FxRate, await self._request("GET", "/fx-rates"))

    async def precheck_payment(self, draft: PaymentDraftInput) -> Precheck:
        # Предпроверка ничего не создаёт: это чтение, тайм-аут — BANK_UNAVAILABLE.
        try:
            payload = await self._request_read_post("/payments/precheck", _body(draft))
        except BankError:
            raise
        return self._one(Precheck, payload)

    async def _request_read_post(self, path: str, body: Any) -> Any:
        url, _, out = self._outgoing(path, None, body)
        started = time.perf_counter()
        try:
            resp = await self._client.post(url, json=out, headers=self._headers(), timeout=self.read_timeout_s)
        except httpx.HTTPError as exc:
            self._record("POST", url, None, out, None, started)
            raise BankError(BankErrorCode.BANK_UNAVAILABLE, "Банк не ответил") from exc
        self._record("POST", url, None, out, resp, started)
        if resp.status_code >= 400:
            try:
                payload = resp.json()
            except ValueError:
                payload = None
            error = self._error_body(payload)
            raise BankError.from_wire(error)  # не ошибка этого банка — «ответ не по контракту»
        try:
            payload = resp.json()
        except ValueError as exc:
            raise BankError(BankErrorCode.BANK_UNAVAILABLE, "Ответ банка не по контракту") from exc
        return self._incoming(payload)

    async def get_document(self, document_id: str) -> Document:
        return self._one(Document, await self._request("GET", f"/documents/{seg(document_id)}"))

    async def list_documents(
        self,
        *,
        status: DocStatus | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        idempotency_key: str | None = None,
        number: str | None = None,
        limit: int = 50,
    ) -> list[Document]:
        params = {
            "status": status,
            "date_from": date_from,
            "date_to": date_to,
            "idempotency_key": idempotency_key,
            "number": number,
            "limit": limit,
        }
        return self._many(Document, await self._request("GET", "/documents", params=params))

    async def create_payment_draft(self, draft: PaymentDraftInput, *, idempotency_key: str) -> Document:
        payload = await self._request("POST", "/documents", json=_body(draft), idempotency_key=idempotency_key)
        return self._one(Document, payload)

    async def create_document(self, draft: DocumentDraftInput, *, idempotency_key: str) -> Document:
        payload = await self._request("POST", "/documents/draft", json=_body(draft), idempotency_key=idempotency_key)
        return self._one(Document, payload)

    async def update_draft(
        self,
        document_id: str,
        patch: dict[str, Any],
        *,
        idempotency_key: str,
        expected_fingerprint: str,
    ) -> Document:
        body = {**{k: _param(v) for k, v in patch.items()}, "expected_fingerprint": expected_fingerprint}
        payload = await self._request(
            "PATCH", f"/documents/{seg(document_id)}", json=body, idempotency_key=idempotency_key
        )
        return self._one(Document, payload)

    async def cancel_draft(self, document_id: str, *, idempotency_key: str) -> Document:
        payload = await self._request("POST", f"/documents/{seg(document_id)}/cancel", idempotency_key=idempotency_key)
        return self._one(Document, payload)

    async def hold_for_fraud(self, document_id: str, signals: list[str], *, idempotency_key: str) -> Document:
        payload = await self._request(
            "POST",
            f"/documents/{seg(document_id)}/fraud-hold",
            json={"signals": list(signals)},
            idempotency_key=idempotency_key,
        )
        return self._one(Document, payload)

    async def link_phone(self, chat_id: int, *, idempotency_key: str) -> bool:
        payload = await self._request(
            "POST", "/phone/telegram", json={"chat_id": int(chat_id)}, idempotency_key=idempotency_key
        )
        return bool(isinstance(payload, dict) and payload.get("linked"))

    async def void_codes(self, *, idempotency_key: str) -> int:
        payload = await self._request("POST", "/codes/void", idempotency_key=idempotency_key)
        return int(payload.get("revoked", 0)) if isinstance(payload, dict) else 0
