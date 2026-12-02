"""Переходник к банку из ТЗ хакатона: `BankGateway` поверх семи запросов API организаторов (`work/tz/text/`).

Помощник ходит только в эти точки — других у банка нет:

    GET   /api/v1/clients/{id}                        клиент и список его счетов
    GET   /api/v1/accounts/{accountNumber}/balance    остаток
    GET   /api/v1/clients/{id}/counterparties         справочник контрагентов
    GET   /api/v1/clients/{id}/documents              документы (платежи) с реквизитами списком attributes[]
    POST  /api/v1/clients/{id}/documents              создать черновик
    PATCH /api/v1/clients/{id}/documents/{documentId} заполнить черновик

Седьмая точка — подпись (`…/sign`) — здесь не вызывается и вызвана быть не может: она в отдельном переходнике
(`bank_tz_signing.py`), который получает только модуль подтверждения.

Чего в API нет, то и здесь честно «нет в API»: поступления, комиссии, лимиты, счета на оплату, календарь, карты.
Выписка и отчёты собираются из исполненных платежей; о том, что поступлений в данных нет, помощник обязан сказать.

Контрагент — это организация (УНП). Счетов у неё может быть несколько: два в справочнике или один в справочнике, а
другой — в прошлых платежах. Основной номер контрагента (`CP-003`) ведёт на счёт из справочника, вариант
(`CP-003~ab12cd`) — на конкретный счёт; все варианты отдаёт `payee_variants`, выбирает человек.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import statistics
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import httpx

from apps.agent.gateway.adapter_kit import (
    Fallbacks,
    LocalReports,
    MappedHttpBank,
    bad_body,
    dump_body,
    not_in_api,
    pick_transactions,
    rank,
    same_day,
    seg,
)
from apps.agent.gateway.bank_tz_ext import TzProducts
from apps.common.bank import (
    EDITABLE_STATUSES,
    Account,
    Balance,
    BankError,
    BankErrorCode,
    ClientProfile,
    Counterparty,
    CounterpartyMatch,
    DocStatus,
    Document,
    FraudHold,
    Limits,
    Payer,
    PaymentDraftInput,
    Precheck,
    RejectReason,
    StatusChange,
    Transaction,
    fingerprint_of,
)
from apps.common.bank_caps import BankCapabilities, BankFeature, BankIdentity
from apps.common.clock import MINSK
from apps.common.money import Currency, q

E = BankErrorCode
NAMESPACE = uuid.UUID(
    "6f0a3c2e-1d4b-4c8e-9a57-2b1f0e7d9c11"
)  # наши ключи идемпотентности → UUID, которого требует банк
PAGE = 100  # наибольшая страница списка документов по описанию
MAX_PAGES = 50

A_AMOUNT = "COMMON_COLUMNS_AMOUNT"
A_PURPOSE = "PAYMENT_PURPOSE"
A_ACCOUNT = "COMMON_COLUMNS_CUSTOMER_ACCOUNT"
A_CURRENCY = "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE"
A_UNP = "COMMON_COLUMNS_CUSTOMER_UNP"
A_DATE = "COMMON_COLUMNS_DOC_DATE"
A_NUMBER = "COMMON_COLUMNS_DOC_NUMBER"
A_REFERENCE = "COMMON_COLUMNS_DOC_REFERENCE"
A_PAYEE = "COMMON_COLUMNS_CONTRAGENT"
A_PAYEE_UNP = "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"
A_PAYEE_ACCOUNT = "COMMON_COLUMNS_CONTRAGENT_ACCOUNT"
A_PAYEE_BANK = "CONTRAGENT_BANK_NAME"
A_PAYEE_BIC = "COMMON_COLUMNS_CONTRAGENT_BANK_BIC"
A_PAYEE_COUNTRY = "COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE"
A_RECEIVED = "COMMON_COLUMNS_DATE_RECEIVED"
A_EXECUTED = "COMMON_COLUMNS_DATE_EXECUTION"
CODES = ("PAYMENT_TYPE", "PAYMENT_URGENCY", "CHARGES_TYPE")  # коды вида платежа, очерёдности и комиссии
CODE_DEFAULTS = {"PAYMENT_TYPE": "1", "PAYMENT_URGENCY": "21", "CHARGES_TYPE": "1"}  # как в примерах описания
# Реквизиты, которые подписывает человек: от них считается отпечаток документа.
SIGNED = (
    *CODES,
    A_DATE,
    A_NUMBER,
    A_ACCOUNT,
    A_CURRENCY,
    A_AMOUNT,
    A_PURPOSE,
    A_PAYEE,
    A_PAYEE_UNP,
    A_PAYEE_ACCOUNT,
    A_PAYEE_BANK,
    A_PAYEE_BIC,
    A_PAYEE_COUNTRY,
)
# Чем черновик отменяют: отмены в API нет, реквизиты очищаются тем же PATCH.
CLEARED = (A_AMOUNT, A_PURPOSE, A_ACCOUNT, A_PAYEE, A_PAYEE_UNP, A_PAYEE_ACCOUNT, A_PAYEE_BANK, A_PAYEE_BIC)

STATUS_BY_ID = {17010: DocStatus.DRAFT, 17015: DocStatus.SIGNED, 17020: DocStatus.ACCEPTED, 17041: DocStatus.EXECUTED}
STATUS_BY_NAME = {
    "черновик": DocStatus.DRAFT,
    "готов к подписанию": DocStatus.DRAFT,
    "ожидает вторую подпись": DocStatus.SIGNED,
    "требуется вторая подпись": DocStatus.SIGNED,
    "подписан": DocStatus.SIGNED,
    "принят банком": DocStatus.ACCEPTED,
    "исполнен": DocStatus.EXECUTED,
    "отклонен": DocStatus.REJECTED,
}
READY_ID, READY_NAME = 17010, "готов к подписанию"
BALANCE_CODES = {"ACCOUNT_NOT_FOUND": E.NOT_FOUND, "ACCESS_DENIED": E.NOT_FOUND, "INVALID_ACCOUNT_FORMAT": E.NOT_FOUND}

ABSENT_NOTE = "Этого раздела банк пока не открыл."
# Счёт, с которого у клиента шли платежи, но в его карточке такого счёта нет (расхождение в данных банка).
FOREIGN_ACCOUNT_TITLE = "Счёт из платежей (в списке счетов клиента его нет)"
FEATURES: tuple[tuple[str, str, str, bool], ...] = (
    ("payments", "Платежи", "платежей", True),
    ("counterparties", "Получатели", "справочника получателей", True),
    ("statements", "Выписка", "выписки", True),
    ("analytics", "Расходы по категориям", "отчётов по расходам", True),
    ("templates", "Шаблоны платежей", "шаблонов платежей", True),
    ("budget", "Платежи в бюджет", "платежей в бюджет", False),
    ("invoices", "Счета на оплату", "счетов на оплату", False),
    ("cards", "Бизнес-карты", "бизнес-карт", True),
    ("tariff_plans", "Пакеты услуг", "пакетов услуг", True),
    ("salary", "Выплаты сотрудникам", "выплат сотрудникам", False),
    ("batch", "Пакет платежей", "пакета платежей", False),
    ("schedules", "Регулярные платежи", "регулярных платежей", False),
    ("acquiring", "Эквайринг", "эквайринга", False),
    ("certificates", "Справки", "справок", True),
    ("deposits", "Депозиты", "депозитов", True),
    ("fx", "Валюта", "валюты и курсов", True),
    ("credits", "Кредиты", "кредитов", True),
    ("credit_request", "Заявка на кредит и овердрафт", "кредитов", True),
    ("overdraft", "Овердрафт к счёту", "подключённого овердрафта", False),
    ("phone_codes", "Код подписи в Telegram", "кодов подписи в Telegram", False),
)


def claims_of(token: str) -> dict[str, Any]:
    """Что написано в пропуске (JWT): номер клиента и пользователя. Подлинность пропуска проверяет банк, не помощник."""
    try:
        body = token.split(".")[1]
        found = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, IndexError, TypeError):
        return {}
    return found if isinstance(found, dict) else {}


def request_id() -> str:
    """Номер запроса для банка (UUID). Девяти цифр подряд в нём быть не должно: обезличивание журнала принимает такую
    строку за УНП и заменяет меткой — тогда запись помощника не сошлась бы с записью банка."""
    while True:
        value = str(uuid.uuid4())
        if not re.search(r"\d{9}", value):
            return value


def route_of(url: str) -> str:
    """Путь запроса шаблоном, как в описании API: без номера клиента, документа и счёта — для журнала."""
    route = re.sub(r"/clients/[^/]+", "/clients/{id}", url)
    route = re.sub(r"/documents/[^/]+", "/documents/{documentId}", route)
    return re.sub(r"/accounts/[^/]+", "/accounts/{accountNumber}", route)


def short_hash(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:10]


def account_id(iban: str) -> str:
    """Номер счёта для помощника: непрозрачный, IBAN в нём не читается."""
    return f"acc_{short_hash(iban)}"


def attrs_of(raw: dict[str, Any]) -> dict[str, str]:
    rows = raw.get("attributes")
    if not isinstance(rows, list):
        raise bad_body()
    return {
        str(r.get("enumName")): r["value"] for r in rows if isinstance(r, dict) and r.get("value") not in (None, "")
    }


def money_of(text: str | None) -> Decimal | None:
    try:
        return q(Decimal(str(text))) if text not in (None, "") else None
    except ArithmeticError:
        return None


def moment(text: str | None) -> datetime | None:
    """«11.11.2026 10:17:45» или «11.11.2026» — время по Минску."""
    for fmt in ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y"):
        try:
            return datetime.strptime(text or "", fmt).replace(tzinfo=MINSK)
        except ValueError:
            continue
    return None


def status_of(raw: dict[str, Any], attrs: dict[str, str]) -> DocStatus:
    status = raw.get("status") if isinstance(raw.get("status"), dict) else {}
    name = str(status.get("name") or "").strip().lower().replace("ё", "е")
    found = STATUS_BY_ID.get(status.get("id")) or STATUS_BY_NAME.get(name)
    if found is None:
        raise bad_body("Банк прислал незнакомый статус документа")
    if found is DocStatus.DRAFT and not any(attrs.get(name) for name in CLEARED):
        return DocStatus.CANCELLED  # пустой черновик: его очистили (отмена) или так и не заполнили
    return found


def ready(raw: dict[str, Any]) -> bool:
    status = raw.get("status") if isinstance(raw.get("status"), dict) else {}
    return status.get("id") == READY_ID or str(status.get("name") or "").strip().lower() == READY_NAME


def fingerprint(raw: dict[str, Any], attrs: dict[str, str]) -> str:
    """Отпечаток подписываемых реквизитов. Банк его не отдаёт — считает переходник; подпись сверяет тем же кодом."""
    return fingerprint_of({"id": str(raw.get("id")), "attributes": {name: attrs.get(name) for name in SIGNED}})


@dataclass
class Variant:
    """Один счёт контрагента и откуда он известен: из справочника или из прошлого платежа."""

    id: str
    iban: str
    bic: str
    bank_name: str
    source: str  # directory | document
    document_ids: list[str] = field(default_factory=list)  # платежи на этот счёт, новые первыми
    last_paid: date | None = None


@dataclass
class Payee:
    """Контрагент целиком: карточка, все его счета и прошлые платежи."""

    id: str
    name: str
    unp: str
    in_directory: bool
    variants: list[Variant] = field(default_factory=list)
    amounts: list[Decimal] = field(default_factory=list)
    last_paid: date | None = None

    def card(self, variant: Variant | None = None) -> Counterparty:
        v = variant or self.variants[0]
        return Counterparty(
            id=v.id if variant is not None else self.id,
            name=self.name,
            unp=self.unp or None,
            iban=v.iban,
            bic=v.bic,
            bank_name=v.bank_name,
            kind="individual_entrepreneur" if self.name.upper().startswith("ИП ") else "legal",
            is_new=not self.amounts,
            payments_count=len(self.amounts),
            last_payment_at=self.last_paid,
            usual_amount=q(Decimal(statistics.median(self.amounts))) if self.amounts else None,
        )


class TzMemory:
    """Что переходник помнит между запросами одного запуска: какой черновик создан по какому ключу. В API банка
    найти документ по ключу нельзя; повтор создания с тем же ключом банк сам сводит к тому же документу."""

    def __init__(self) -> None:
        self.keys: dict[tuple[str, str], tuple[str, str]] = {}  # (клиент, ключ) → (тело, документ)
        self.by_agent: set[str] = set()  # документы, созданные помощником
        # получатели из счетов, которые человек приложил: в справочник банка их добавить нельзя (в API такого нет),
        # реквизиты уходят прямо в документ. вход человека → номер → реквизиты: другой вход того же клиента их не видит
        self.from_files: dict[str, dict[str, dict[str, str]]] = {}


class BankTzGateway(TzProducts, LocalReports, Fallbacks, MappedHttpBank):
    """`BankGateway` банка из ТЗ: чтение и черновики по пропуску человека."""

    name = "bank_tz"
    PREFIX = "/api/v1"
    KEY_HEADER = "X-Idempotency-Key"
    CHANNEL_HEADER = "X-Channel"  # в описании API его нет; по нему журнал действий банка отличает помощника от человека
    wire_log: Any = None  # запись запросов и ответов хода (wire_log.py)

    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        *,
        memory: TzMemory | None = None,
        bank_name: str = "",
        **kwargs: Any,
    ) -> None:
        super().__init__(client, token, **kwargs)
        claims = claims_of(token)
        self.client_id = str(claims.get("sub") or "")
        self.box = str(claims.get("box") or "")  # на сайте у каждого посетителя своя копия данных банка
        self.owner = f"{self.client_id}~{self.box}" if self.box else self.client_id
        self.user_id = claims.get("uid")
        self.memory = memory or TzMemory()
        self.bank_name = bank_name
        self.entry = f"{self.client_id}|{hashlib.sha256(token.encode()).hexdigest()[:12]}"  # этот вход этого клиента
        self.exchanges: list[dict[str, Any]] = []  # запросы к API за этот ход: метод, путь, X-Request-ID, код, время
        self._client_raw: dict[str, Any] | None = None
        self._docs_raw: list[dict[str, Any]] | None = None
        self._incoming_raw: list[dict[str, Any]] = []  # поступления: получатель — счёт клиента
        self._directory_raw: list[dict[str, Any]] | None = None

    # --- провод ----------------------------------------------------------------------------------------------------
    def _headers(self, key: str | None) -> dict[str, str]:
        headers = super()._headers(None)
        headers["X-Request-ID"] = request_id()  # банк требует UUID на каждый запрос; он же — в журнале
        if key is not None:
            headers[self.KEY_HEADER] = str(uuid.uuid5(NAMESPACE, f"{self.client_id}|{key}"))
        return headers

    async def call(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
        key: str | None = None,
        read: bool = False,
    ) -> Any:
        """Запрос к банку с записью: что ушло и что пришло — для журнала и экрана «как помощник спросил банк»."""
        if not self.client_id:
            raise BankError(E.ACCESS_DENIED, "В пропуске нет номера клиента")
        write = method != "GET" and not read
        query = {k: v for k, v in (params or {}).items() if v is not None}
        headers = self._headers(key)
        content: bytes | None = None
        if body is not None:
            content = dump_body(body)
            headers["Content-Type"] = "application/json"
        url = path if path.startswith("/internal/") else self.PREFIX + path  # «прислать код» — не из их семи запросов
        started, resp = time.perf_counter(), None
        try:
            resp = await self._client.request(
                method,
                url,
                params=query or None,
                content=content,
                headers=headers,
                timeout=self.write_timeout_s if write else self.read_timeout_s,
            )
        except httpx.TimeoutException as exc:
            details = {"idempotency_key": key} if key else {}
            raise BankError(
                E.STATUS_UNKNOWN if write else E.BANK_UNAVAILABLE, "Банк не ответил вовремя", details=details
            ) from exc
        except httpx.HTTPError as exc:
            raise BankError(E.BANK_UNAVAILABLE, "Нет связи с банком") from exc
        finally:
            self._record(method, url, query, body, resp, started, headers["X-Request-ID"])
        payload = self._json(resp)
        if resp.status_code >= 400:
            raise self._error(resp.status_code, payload, write=write, key=key)
        if payload is None:
            raise bad_body()
        return payload

    def _record(
        self,
        method: str,
        url: str,
        params: Any,
        body: Any,
        resp: httpx.Response | None,
        started: float,
        request_id: str,
    ) -> None:
        ms = (time.perf_counter() - started) * 1000
        status = resp.status_code if resp is not None else 0  # 0 — банк не ответил
        self.exchanges.append(
            {"method": method, "path": url, "route": route_of(url), "request_id": request_id, "status": status,
             "ms": int(ms)}
        )  # fmt: skip
        if self.wire_log is None:
            return
        payload = self._json(resp) if resp is not None else None
        self.wire_log.add(
            self.trace_id,
            api=self.PREFIX,
            at=datetime.now(UTC),
            method=method,
            url=url,
            params=params,
            request=body,
            status=status,
            response=payload,
            ms=ms,
            request_id=request_id,
        )

    def _error(self, status: int, payload: Any, *, write: bool, key: str | None) -> BankError:
        """Ошибка банка → общая. У остатка — `{error: {code, message}}`, у остальных — `{status, error, message}`."""
        text, code = "", None
        if isinstance(payload, dict):
            inner = payload.get("error")
            if isinstance(inner, dict):
                text, code = str(inner.get("message") or ""), BALANCE_CODES.get(str(inner.get("code")))
            else:
                text = str(payload.get("message") or "")
        details: dict[str, Any] = {"http_status": status}
        if status == 504:
            return BankError(
                E.STATUS_UNKNOWN if write else E.BANK_UNAVAILABLE,
                text or "Банк не ответил вовремя",
                details=details | ({"idempotency_key": key} if key else {}),
            )
        if status >= 500 or status == 429:
            return BankError(E.BANK_UNAVAILABLE, text or "Банк недоступен", details=details)
        if code is not None:
            return BankError(code, text, details=details | {"entity": "account"})
        if status in (401, 403):
            return BankError(E.ACCESS_DENIED, text, details=details)
        if status == 404:
            return BankError(
                E.NOT_FOUND, text, details=details | {"entity": "document" if "/documents/" in text else "object"}
            )
        if status == 409:
            return BankError(E.ALREADY_PROCESSED, text, details=details)
        if status in (400, 422):
            low = text.lower()
            at = (
                "amount"
                if "сумм" in low
                else "payee.iban"
                if "iban" in low
                else "purpose"
                if "назначен" in low
                else None
            )
            return BankError(E.INVALID_REQUISITES, text, field=at, details=details | {"reason": "format"})
        return bad_body()

    # --- сырьё: клиент, справочник, документы (в пределах хода читаются один раз) -----------------------------------
    async def _client_data(self) -> dict[str, Any]:
        if self._client_raw is None:
            found = await self.call("GET", f"/clients/{seg(self.client_id)}")
            if not isinstance(found, dict) or not isinstance(found.get("accounts"), list):
                raise bad_body()
            self._client_raw = found
        return self._client_raw

    async def _directory(self) -> list[dict[str, Any]]:
        if self._directory_raw is None:
            found = await self.call("GET", f"/clients/{seg(self.client_id)}/counterparties")
            if not isinstance(found, list) or not all(isinstance(x, dict) for x in found):
                raise bad_body()
            self._directory_raw = found
        return self._directory_raw

    async def _documents(self) -> list[dict[str, Any]]:
        """Все документы клиента. Отбора по контрагенту у банка нет — отбирает переходник; страницы — по сто."""
        if self._docs_raw is None:
            found: list[dict[str, Any]] = []
            for page in range(MAX_PAGES):
                part = await self.call(
                    "GET", f"/clients/{seg(self.client_id)}/documents", params={"limit": PAGE, "offset": page * PAGE}
                )
                if not isinstance(part, list) or not all(isinstance(x, dict) for x in part):
                    raise bad_body()
                found += part
                if len(part) < PAGE:
                    break
            else:  # молча отдать часть списка нельзя: по ней посчитали бы неверный итог
                raise BankError(E.BANK_UNAVAILABLE, "Список прочитан не целиком", details={"reason": "too_many_pages"})
            # Поступление — документ, где получатель — счёт самого клиента, а плательщик — не он. Документом клиента
            # (подписать, изменить, повторить) оно не является: в платежи, получатели и «счета клиента» не идёт.
            own = {str(x) for x in (await self._client_data())["accounts"] if x}
            coming = [r for r in found if self._is_incoming(attrs_of(r), own)]
            self._incoming_raw = coming
            self._docs_raw = [r for r in found if r not in coming]
        return self._docs_raw

    @staticmethod
    def _is_incoming(attrs: dict[str, str], own: set[str]) -> bool:
        return attrs.get(A_PAYEE_ACCOUNT, "") in own and attrs.get(A_ACCOUNT, "") not in own

    def _forget(self) -> None:
        self._docs_raw = None
        self._incoming_raw = []

    # --- счета -------------------------------------------------------------------------------------------------------
    async def get_profile(self) -> ClientProfile:
        raw = await self._client_data()
        name = str(raw.get("name") or "")
        kind = raw.get("type") if isinstance(raw.get("type"), dict) else {}
        long, short = str(kind.get("description") or ""), str(kind.get("nameShort") or "")
        brief = f"{short} {name[len(long) :].strip()}" if long and short and name.startswith(long) else name
        return ClientProfile(id=self.client_id, name=name, short_name=brief, unp=str(raw.get("unp") or ""))

    async def _ibans(self) -> list[tuple[str, bool]]:
        """Счета клиента: из его карточки и — отдельно помеченные — те, с которых шли платежи, но в карточке их нет."""
        listed = [str(x) for x in (await self._client_data())["accounts"] if x]
        used: list[str] = []
        for raw in await self._documents():
            iban = attrs_of(raw).get(A_ACCOUNT)
            if iban and iban not in listed and iban not in used:
                used.append(iban)
        return [(iban, True) for iban in listed] + [(iban, False) for iban in used]

    async def list_accounts(self) -> list[Account]:
        found: list[Account] = []
        for n, (iban, listed) in enumerate(await self._ibans()):
            title = "Расчётный счёт BYN" if listed else FOREIGN_ACCOUNT_TITLE
            found.append(
                Account(
                    id=account_id(iban),
                    kind="current",
                    title=title,
                    iban=iban,
                    currency=Currency.BYN,
                    is_default=n == 0,
                )
            )
        return found

    async def _iban(self, acc_id: str) -> str:
        for iban, _listed in await self._ibans():
            if account_id(iban) == acc_id:
                return iban
        raise BankError(E.NOT_FOUND, "Счёт не найден", details={"entity": "account"})

    async def get_balance(self, account_id: str) -> Balance:  # noqa: A002 — имя из общего контракта
        iban = await self._iban(account_id)
        raw = await self.call("GET", f"/accounts/{seg(iban)}/balance")
        value = money_of(raw.get("balance")) if isinstance(raw, dict) else None
        if value is None or (raw.get("currency") or {}).get("alphaCode") not in (None, "BYN"):
            raise bad_body()
        return Balance(
            account_id=account_id, currency=Currency.BYN, balance=value, available=value, as_of=self.clock.now()
        )

    async def get_limits(self, account_id: str) -> Limits:  # noqa: A002
        return await self.limits_unknown(account_id)

    # --- контрагенты -------------------------------------------------------------------------------------------------
    async def _payees(self) -> dict[str, Payee]:
        """Контрагенты клиента: справочник банка и получатели прошлых платежей, сведённые по УНП."""
        found: dict[str, Payee] = {}
        by_unp: dict[str, Payee] = {}
        for row in await self._directory():
            cp_id, unp, iban = (
                str(row.get("counterparty_id") or ""),
                str(row.get("unp") or ""),
                str(row.get("account") or ""),
            )
            if not cp_id or not iban:
                continue
            # второй счёт контрагента бывает и строкой с тем же номером, и отдельной строкой с тем же УНП — это один
            # контрагент с двумя счетами
            payee = found.get(cp_id) or (by_unp.get(unp) if unp else None)
            if payee is None:
                payee = found[cp_id] = Payee(id=cp_id, name=str(row.get("name") or ""), unp=unp, in_directory=True)
                by_unp.setdefault(unp, payee)
            if all(v.iban != iban for v in payee.variants):
                payee.variants.append(
                    Variant(
                        id=f"{payee.id}~{short_hash(iban)[:6]}",
                        iban=iban,
                        bic=str(row.get("bic") or ""),
                        bank_name=str(row.get("bank") or ""),
                        source="directory",
                    )
                )
        for cp_id, row in self.memory.from_files.get(self.entry, {}).items():
            if cp_id in found or row["unp"] in by_unp:
                continue
            payee = found[cp_id] = Payee(id=cp_id, name=row["name"], unp=row["unp"], in_directory=False)
            by_unp.setdefault(row["unp"], payee)
            payee.variants.append(
                Variant(id=f"{cp_id}~{short_hash(row['iban'])[:6]}", iban=row["iban"], bic=row["bic"], bank_name="",
                        source="invoice")  # fmt: skip
            )
        docs = sorted(await self._documents(), key=lambda d: int(d.get("id") or 0), reverse=True)
        for raw in docs:
            attrs = attrs_of(raw)
            unp, iban, name = attrs.get(A_PAYEE_UNP, ""), attrs.get(A_PAYEE_ACCOUNT, ""), attrs.get(A_PAYEE, "")
            if not iban or not name or status_of(raw, attrs) not in (DocStatus.EXECUTED, DocStatus.ACCEPTED):
                continue
            payee = by_unp.get(unp) if unp else None
            if payee is None:
                cp_id = f"hist_{short_hash(unp or name)}"
                payee = found.get(cp_id)
                if payee is None:
                    payee = found[cp_id] = Payee(id=cp_id, name=name, unp=unp, in_directory=False)
                    by_unp.setdefault(unp, payee)
            variant = next((v for v in payee.variants if v.iban == iban), None)
            if variant is None:
                variant = Variant(
                    id=f"{payee.id}~{short_hash(iban)[:6]}",
                    iban=iban,
                    bic=attrs.get(A_PAYEE_BIC, ""),
                    bank_name=attrs.get(A_PAYEE_BANK, ""),
                    source="document",
                )
                payee.variants.append(variant)
            paid = moment(attrs.get(A_EXECUTED) or attrs.get(A_RECEIVED) or attrs.get(A_DATE))
            day = paid.date() if paid else None
            variant.document_ids.append(str(raw.get("id")))
            variant.last_paid = variant.last_paid or day
            payee.last_paid = payee.last_paid or day
            amount = money_of(attrs.get(A_AMOUNT))
            if amount is not None:
                payee.amounts.append(amount)
        return found

    async def _payee(self, counterparty_id: str) -> tuple[Payee, Variant | None]:
        head = counterparty_id.split("~", 1)[0]
        payee = (await self._payees()).get(head)
        if payee is None or not payee.variants:
            raise BankError(E.NOT_FOUND, "Контрагент не найден", details={"entity": "counterparty"})
        if "~" not in counterparty_id:
            return payee, None
        variant = next((v for v in payee.variants if v.id == counterparty_id), None)
        if variant is None:
            raise BankError(E.NOT_FOUND, "Контрагент не найден", details={"entity": "counterparty"})
        return payee, variant

    def remember_payee(self, *, name: str, unp: str, iban: str, bic: str) -> str:
        """Получатель из счёта, которого нет в справочнике банка: запомнить реквизиты на время работы и вернуть его
        номер. Запросов к банку нет — в API нельзя добавить контрагента; реквизиты уйдут в сам документ."""
        cp_id = f"file_{short_hash(unp or iban)}"
        row = {"name": name, "unp": unp, "iban": iban, "bic": bic}
        self.memory.from_files.setdefault(self.entry, {})[cp_id] = row
        return cp_id

    async def search_counterparties(self, query: str, limit: int = 5) -> list[CounterpartyMatch]:
        cards = [p.card() for p in (await self._payees()).values() if p.variants]
        return rank(query, cards, limit)

    async def get_counterparty(self, counterparty_id: str) -> Counterparty:
        payee, variant = await self._payee(counterparty_id)
        return payee.card(variant)

    async def payee_variants(self, counterparty_id: str) -> list[dict[str, Any]]:
        """Все известные счета контрагента: откуда каждый (справочник или платёж №…) и когда на него платили.
        Счетов больше одного — выбирает человек; контрагента нет в справочнике — помощник говорит об этом."""
        payee, _variant = await self._payee(counterparty_id)
        return [
            {
                "counterparty_id": v.id,
                "iban": v.iban,
                "bank_name": v.bank_name,
                "bic": v.bic,
                "source": v.source,
                "document_ids": list(v.document_ids),
                "last_paid": v.last_paid,
                "in_directory": payee.in_directory,
            }
            for v in payee.variants
        ]

    # --- платежи и документы -----------------------------------------------------------------------------------------
    async def list_transactions(
        self,
        account_id: str,
        date_from: date,
        date_to: date,
        *,
        query: str | None = None,  # noqa: A002
        direction: str | None = None,
        counterparty_id: str | None = None,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
        limit: int = 200,
    ) -> list[Transaction]:
        """Строки выписки: исполненные платежи клиента и поступления — документы, где получатель — его счёт (такие
        есть в своём наборе данных; в черновом наборе организаторов поступлений нет)."""
        iban = await self._iban(account_id)
        payees = await self._payees()
        ids = {v.iban + "|" + p.unp: p.id for p in payees.values() for v in p.variants}
        rows: list[Transaction] = []
        for raw in await self._documents():
            attrs = attrs_of(raw)
            amount, at = money_of(attrs.get(A_AMOUNT)), moment(attrs.get(A_EXECUTED) or attrs.get(A_DATE))
            if attrs.get(A_ACCOUNT) != iban or amount is None or at is None:
                continue
            if status_of(raw, attrs) is not DocStatus.EXECUTED:
                continue
            payee_id = ids.get(attrs.get(A_PAYEE_ACCOUNT, "") + "|" + attrs.get(A_PAYEE_UNP, ""))
            rows.append(
                Transaction(
                    id=f"tx_{raw.get('id')}",
                    account_id=account_id,
                    booked_at=at,
                    direction="debit",
                    amount=amount,
                    currency=Currency.BYN,
                    counterparty_id=payee_id,
                    counterparty_name=attrs.get(A_PAYEE, ""),
                    purpose=attrs.get(A_PURPOSE, ""),
                    document_id=str(raw.get("id")),
                )
            )
        by_unp = {p.unp: p for p in payees.values() if p.unp}
        for raw in self._incoming_raw:
            attrs = attrs_of(raw)
            amount, at = money_of(attrs.get(A_AMOUNT)), moment(attrs.get(A_EXECUTED) or attrs.get(A_DATE))
            if attrs.get(A_PAYEE_ACCOUNT) != iban or amount is None or at is None:
                continue
            if status_of(raw, attrs) is not DocStatus.EXECUTED:
                continue
            payer = by_unp.get(attrs.get(A_UNP, ""))
            rows.append(
                Transaction(
                    id=f"tx_{raw.get('id')}",
                    account_id=account_id,
                    booked_at=at,
                    direction="credit",
                    amount=amount,
                    currency=Currency.BYN,
                    counterparty_id=payer.id if payer else None,
                    counterparty_name=payer.name if payer else f"Плательщик, УНП {attrs.get(A_UNP, '—')}",
                    purpose=attrs.get(A_PURPOSE, ""),
                    document_id=None,
                )
            )
        head = (counterparty_id or "").split("~", 1)[0] or None
        found = pick_transactions(
            same_day(rows, date_from, date_to),
            query=query,
            direction=direction,
            counterparty_id=head,
            amount_min=amount_min,
            amount_max=amount_max,
        )
        return sorted(found, key=lambda t: t.booked_at, reverse=True)[:limit]

    async def _document(self, raw: dict[str, Any]) -> Document:
        attrs = attrs_of(raw)
        doc_id, status = str(raw.get("id")), status_of(raw, attrs)
        client = await self._client_data()
        amount = money_of(attrs.get(A_AMOUNT))
        iban, payee_iban = attrs.get(A_ACCOUNT, ""), attrs.get(A_PAYEE_ACCOUNT, "")
        payee_card: Counterparty | None = None
        if payee_iban and attrs.get(A_PAYEE):
            known = next(
                (
                    (p, v)
                    for p in (await self._payees()).values()
                    for v in p.variants
                    if v.iban == payee_iban and p.unp == attrs.get(A_PAYEE_UNP, "")
                ),
                None,
            )
            payee_card = known[0].card(known[1]) if known else None
            payee_card = payee_card or Counterparty(
                id=f"hist_{short_hash(attrs.get(A_PAYEE_UNP) or attrs[A_PAYEE])}",
                name=attrs[A_PAYEE],
                iban=payee_iban,
                bic="",
                bank_name="",
            )
            payee_card = payee_card.model_copy(
                update={
                    "name": attrs[A_PAYEE],
                    "unp": attrs.get(A_PAYEE_UNP) or None,
                    "bic": attrs.get(A_PAYEE_BIC, payee_card.bic),
                    "bank_name": attrs.get(A_PAYEE_BANK, payee_card.bank_name),
                }
            )
        fields = None
        if amount is not None and amount > 0 and iban and payee_card is not None and attrs.get(A_PURPOSE):
            fields = PaymentDraftInput(
                from_account_id=account_id(iban),
                counterparty_id=payee_card.id,
                amount=amount,
                purpose=attrs[A_PURPOSE][:210],
            )
        received, executed = moment(attrs.get(A_RECEIVED)), moment(attrs.get(A_EXECUTED))
        created = moment(attrs.get(A_DATE)) or received or self.clock.now()
        history = [StatusChange(status=DocStatus.ACCEPTED, at=received)] if received else []
        history += [StatusChange(status=DocStatus.EXECUTED, at=executed)] if executed else []
        bank_status = raw.get("status") if isinstance(raw.get("status"), dict) else {}
        note = str(bank_status.get("businessDescription") or "")
        reason = None
        if status is DocStatus.REJECTED:
            lack = "недостаточно" in note.lower()
            reason = RejectReason(code=E.INSUFFICIENT_FUNDS if lack else E.INVALID_REQUISITES, bank_message=note)
        mark = fingerprint(raw, attrs)
        return Document(
            id=doc_id,
            number=doc_id,
            type="payment_order",
            title="Платёжное поручение",
            status=status,
            fields=fields,
            payer=Payer(
                account_id=account_id(iban),
                iban=iban,
                name=str(client.get("name") or ""),
                unp=str(client.get("unp") or ""),
            )
            if iban
            else None,
            payee=payee_card,
            details={
                "doc_number": attrs.get(A_NUMBER),
                "reference": attrs.get(A_REFERENCE),
                "bank_status": bank_status.get("name"),
                "bank_status_id": bank_status.get("id"),
                "bank_note": note or None,
                "ready_to_sign": ready(raw),
                "favorite": bool(raw.get("isFavorite")),
                "source": "API банка: документы клиента",
            },
            amount=amount,
            fingerprint=mark,
            fingerprint_short=f"{mark[:4]}-{mark[4:8]}".upper(),
            created_at=created,
            updated_at=executed or received,
            created_via="agent" if doc_id in self.memory.by_agent else "web",
            status_history=history,
            reject_reason=reason,
            trace_id=None,
        )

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
        raws = await self._documents()
        if idempotency_key is not None:
            known = self.memory.keys.get((self.owner, idempotency_key))
            raws = [r for r in raws if known is not None and str(r.get("id")) == known[1]]
        if number is not None:
            wanted = number.strip().lstrip("№ ").strip()
            raws = [r for r in raws if wanted in (str(r.get("id")), attrs_of(r).get(A_NUMBER))]
        found = [await self._document(r) for r in raws]
        if status is not None:
            found = [d for d in found if d.status is status]
        if date_from is not None:
            found = [d for d in found if d.created_at.astimezone(MINSK).date() >= date_from]
        if date_to is not None:
            found = [d for d in found if d.created_at.astimezone(MINSK).date() <= date_to]
        found.sort(key=lambda d: (d.created_at, int(d.id) if d.id.isdigit() else 0), reverse=True)
        return found[:limit]

    async def get_document(self, document_id: str) -> Document:
        if self.is_ext(document_id):
            return await self.ext_document(document_id)  # заявка банка: свои точки (bank_tz_ext.py)
        for raw in await self._documents():
            if str(raw.get("id")) == str(document_id):
                return await self._document(raw)
        raise BankError(E.NOT_FOUND, "Документ не найден", details={"entity": "document"})

    async def precheck_payment(self, draft: PaymentDraftInput) -> Precheck:
        return await self.precheck_locally(draft)

    # --- черновики ---------------------------------------------------------------------------------------------------
    async def _requisites(self, counterparty_id: str) -> dict[str, str]:
        payee, variant = await self._payee(counterparty_id)
        v = variant or payee.variants[0]
        return {
            A_PAYEE: payee.name,
            A_PAYEE_UNP: payee.unp,
            A_PAYEE_ACCOUNT: v.iban,
            A_PAYEE_BANK: v.bank_name,
            A_PAYEE_BIC: v.bic,
            A_PAYEE_COUNTRY: "112",
        }

    async def _next_number(self) -> str:
        numbers = [int(n) for raw in await self._documents() if (n := attrs_of(raw).get(A_NUMBER, "")).isdigit()]
        return str(max(numbers) + 1) if numbers else f"{self.clock.today():%Y%m%d}1"

    async def _patch(self, document_id: str, values: dict[str, str | None]) -> Document:
        body = {"attributes": [{"enumName": k, "value": v} for k, v in values.items()]}
        path = f"/clients/{seg(self.client_id)}/documents/{seg(document_id)}"
        try:
            raw = await self.call("PATCH", path, body=body)
        finally:
            self._forget()
        if not isinstance(raw, dict):
            raise bad_body()
        return await self._document(raw)

    async def create_payment_draft(self, draft: PaymentDraftInput, *, idempotency_key: str) -> Document:
        same = draft.model_dump_json()
        before = self.memory.keys.get((self.owner, idempotency_key))
        if before is not None and before[0] != same:
            raise BankError(
                E.ALREADY_PROCESSED,
                "Ключ уже использован для другого документа",
                details={"reason": "idempotency_conflict", "document_id": before[1]},
            )
        if draft.currency is not Currency.BYN:
            raise BankError(
                E.INVALID_REQUISITES,
                "Банк принимает платежи только в BYN",
                field="currency",
                details={"reason": "format"},
            )
        iban = await self._iban(draft.from_account_id)
        values: dict[str, str | None] = dict(await self._requisites(draft.counterparty_id))
        if before is not None:
            doc = await self.get_document(before[1])
            if doc.status is not DocStatus.CANCELLED:
                return doc  # тот же ключ и то же тело — тот же документ, второго не создаём
        latest = max(await self._documents(), key=lambda d: int(d.get("id") or 0), default=None)
        codes = attrs_of(latest) if latest else {}
        values |= {name: codes.get(name) or CODE_DEFAULTS[name] for name in CODES}
        values |= {
            A_NUMBER: await self._next_number(),
            A_ACCOUNT: iban,
            A_CURRENCY: "933",
            A_AMOUNT: f"{q(draft.amount):.2f}",
            A_PURPOSE: draft.purpose,
        }
        body = {"docType": "PAYDOCBY", "serviceType": "INTERNET_CLIENT", "customerCreatorId": self.user_id}
        try:
            made = await self.call("POST", f"/clients/{seg(self.client_id)}/documents", body=body, key=idempotency_key)
        finally:
            self._forget()
        doc_id = str(made.get("id") or "") if isinstance(made, dict) else ""
        if not doc_id:
            raise bad_body()
        self.memory.keys[(self.owner, idempotency_key)] = (same, doc_id)
        self.memory.by_agent.add(doc_id)
        return await self._patch(doc_id, values)

    async def update_draft(
        self, document_id: str, patch: dict[str, Any], *, idempotency_key: str, expected_fingerprint: str
    ) -> Document:
        doc = await self.get_document(document_id)
        gone = {"document_id": doc.id, "status": doc.status.value}
        if doc.status not in EDITABLE_STATUSES:
            raise BankError(E.ALREADY_PROCESSED, "Документ уже нельзя изменить", details=gone)
        if doc.fingerprint != expected_fingerprint:
            raise BankError(E.ALREADY_PROCESSED, "Документ изменён", details=gone | {"reason": "fingerprint_changed"})
        values: dict[str, str | None] = {}
        for name, value in patch.items():
            if name == "amount":
                amount = money_of(str(value))
                if amount is None or amount <= 0:
                    raise BankError(
                        E.INVALID_REQUISITES,
                        "Сумма должна быть больше нуля",
                        field="amount",
                        details={"reason": "format"},
                    )
                values[A_AMOUNT] = f"{amount:.2f}"
            elif name == "purpose":
                values[A_PURPOSE] = str(value)
            elif name == "from_account_id":
                values[A_ACCOUNT] = await self._iban(str(value))
            elif name == "counterparty_id":
                values |= await self._requisites(str(value))
            else:
                raise BankError(
                    E.INVALID_REQUISITES, "Это поле не правится", field=name, details={"reason": "unexpected_field"}
                )
        return await self._patch(document_id, values)

    async def cancel_draft(self, document_id: str, *, idempotency_key: str) -> Document:
        """Отмены в API нет: реквизиты черновика очищаются. Такой документ подписать нельзя — он снова «Черновик»."""
        if self.is_ext(document_id):
            return await self.ext_cancel(document_id, idempotency_key)  # заявку банк отменяет сам
        doc = await self.get_document(document_id)
        if doc.status is DocStatus.CANCELLED:
            return doc.model_copy(update={"details": {**doc.details, "cleared": True}})
        if doc.status not in EDITABLE_STATUSES:
            raise BankError(
                E.ALREADY_PROCESSED,
                "Документ уже нельзя отменить",
                details={"document_id": doc.id, "status": doc.status.value},
            )
        done = await self._patch(document_id, dict.fromkeys(CLEARED))
        # пометка для ответа: документ не отменён, а очищен — пустая запись в банке осталась (запись 02.12 13:35)
        return done.model_copy(update={"details": {**done.details, "cleared": True}})

    async def hold_for_fraud(self, document_id: str, signals: list[str], *, idempotency_key: str) -> Document:  # noqa: ARG002
        """Пауза «похоже на обман»: внутренняя точка банка (в семи запросах из описания её нет). До конца паузы банк
        не выдаёт код и не принимает подпись — ни из чата, ни из формы."""
        path = f"/internal/v1/clients/{seg(self.client_id)}/documents/{seg(document_id)}/hold"
        held = await self.call("POST", path, body={"signals": list(signals)})
        self._forget()
        doc = await self.get_document(document_id)
        hold = FraudHold(signals=[str(s) for s in held.get("signals") or []], set_at=held["setAt"],
                         pause_s=int(held.get("pauseSeconds") or 0), release_at=held["releaseAt"],
                         seconds_left=int(held.get("secondsLeft") or 0))  # fmt: skip
        return doc.model_copy(update={"fraud_hold": hold})

    async def audit(self, event: str, document_id: str | None = None, amount: str | None = None,
                    payee: str | None = None, actor: str | None = None) -> None:
        """Событие аудита в журнале действий банка: черновик показан на подтверждение, человек согласился или отказался.
        Журнал — подспорье, а не условие: банк не ответил — ход не ломается."""
        body: dict[str, Any] = {"event": event}
        if document_id:
            body["documentId"] = str(document_id)
        if amount:
            body["amount"] = amount
        if payee:
            body["payee"] = payee
        if actor:
            body["actor"] = actor
        try:
            await self.call("POST", "/internal/v1/audit", body=body)
        except Exception:  # noqa: BLE001 — запись в журнал не должна ронять ответ
            return

    async def set_favorite(self, document_id: str, favorite: bool) -> Document:
        """Признак «избранное» у документа — так в этом банке устроены шаблоны."""
        path = f"/clients/{seg(self.client_id)}/documents/{seg(document_id)}"
        try:
            raw = await self.call("PATCH", path, body={"isFavorite": bool(favorite), "attributes": []})
        finally:
            self._forget()
        return await self._document(raw)

    # --- возможности -------------------------------------------------------------------------------------------
    async def get_capabilities(self) -> BankCapabilities:
        features = [
            BankFeature(key=key, title=title, genitive=genitive, available=have, note="" if have else ABSENT_NOTE)
            for key, title, genitive, have in FEATURES
        ]
        return BankCapabilities(
            bank=BankIdentity(name=self.bank_name),
            features=features,
            documents={"payment_order": "Платёжное поручение"},
        )


def _absent(name: str) -> Any:
    async def method(self: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ARG001
        raise not_in_api(name)

    method.__name__ = name
    return method


# Чего в API банка из ТЗ нет: честный отказ «нет в API», а не выдуманные данные.
ABSENT = (
    "flag_invoice",
    "link_phone",
    "void_codes",
    "list_employees",
    "list_templates",
    "get_overdraft",
)
for _name in ABSENT:
    setattr(BankTzGateway, _name, _absent(_name))
