"""Общее для переходников, сделанных заготовкой (`scripts/new_bank_adapter.py`): провод к банку, ошибки, перевод полей.

Переходник нового банка — таблица соответствия (что у них как называется) и методы `BankGateway`. Всё, что у таких
переходников одинаково, лежит здесь и проверено один раз:

- запрос: пропуск и служебные заголовки, тайм-ауты (чтение — `BANK_UNAVAILABLE`, запись — `STATUS_UNKNOWN`),
  идентификатор — ровно один сегмент адреса;
- ответ: конверт, список и его продолжение, деньги без float (строкой, числом, копейками, «units + scale»), даты;
- ошибка: код банка → `BankErrorCode`; непонятная ошибка никогда не становится «успехом»;
- чего в API банка нет — честный отказ `not_in_api`, а не выдуманные данные.

Методов подписи здесь нет и быть не может: они живут в отдельном переходнике и нужны только модулю подтверждения.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

from apps.common import money_reports
from apps.common import moneylogic as ml
from apps.common.bank import (
    Account,
    Balance,
    BankError,
    BankErrorCode,
    Counterparty,
    CounterpartyMatch,
    Document,
    Limits,
    PaymentDraftInput,
    Precheck,
    Transaction,
    fingerprint_of,
)
from apps.common.bank_money import MonthlyReport, SpendingReport, StatementReport, TrendReport
from apps.common.bank_wave2 import Statement
from apps.common.clock import MINSK, Clock, SystemClock
from apps.common.money import Currency, q

T = TypeVar("T")
E = BankErrorCode
Z = Decimal("0.00")
NOT_IN_API = "not_in_api"
MAX_PAGES = 100  # предел строк — тысяча, страница — от десяти: длиннее — ошибка, а не молча обрезанный список

# Ответ банка без кода ошибки: что он значит по статусу HTTP.
BY_STATUS: dict[int, BankErrorCode] = {
    400: E.INVALID_REQUISITES,
    401: E.ACCESS_DENIED,
    402: E.INSUFFICIENT_FUNDS,
    403: E.ACCESS_DENIED,
    404: E.NOT_FOUND,
    409: E.ALREADY_PROCESSED,
    410: E.NOT_FOUND,
    412: E.ALREADY_PROCESSED,
    422: E.INVALID_REQUISITES,
    423: E.ACCOUNT_BLOCKED,
}


def not_in_api(method: str) -> BankError:
    """Метода в API этого банка нет: честный отказ. Операции с такими данными выключают в пульте банка."""
    return BankError(E.BANK_UNAVAILABLE, "В API банка этого нет", details={"reason": NOT_IN_API, "method": method})


def bad_body(text: str = "Ответ банка не по контракту") -> BankError:
    return BankError(E.BANK_UNAVAILABLE, text, details={"reason": "bad_body"})


def seg(value: Any) -> str:
    """Идентификатор — ровно один сегмент пути: «doc_x/sign?» не превратится в другой адрес банка."""
    text = quote(str(value), safe="")
    if text in ("", ".", ".."):
        raise BankError(E.NOT_FOUND, "Пустой идентификатор", details={"entity": "object"})
    return text


# --- соответствие полей -----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class F:
    """Одно поле нашей модели: где оно у банка и как его прочитать.

    path — путь в ответе банка: «rest», «amount.value»; kind — text, money, minor (копейки целым числом), rate, date,
    time, epoch, bool, int, one и many (вложенные объекты, их поля — в `fields`); values — значения банка → наши.
    """

    path: str
    kind: str = "text"
    values: dict[str, str] = field(default_factory=dict)
    fields: dict[str, F] = field(default_factory=dict)
    default: Any = None


Map = dict[str, F]


def dig(data: Any, path: str) -> Any:
    """Значение по пути через точку; нет такого — None. Пустой путь — сам объект."""
    cur = data
    for part in path.split(".") if path else []:
        cur = cur.get(part) if isinstance(cur, dict) else None
        if cur is None:
            return None
    return cur


def plant(data: dict[str, Any], path: str, value: Any) -> None:
    """Положить значение по пути через точку, создавая вложенные объекты."""
    *head, last = path.split(".")
    cur = data
    for part in head:
        cur = cur.setdefault(part, {})
    cur[last] = value


def number(value: Any) -> Decimal | None:
    """Число банка в Decimal: строка, целое, десятичное (разобранное без float), «units + scale», «value»."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, dict):
        units, scale = value.get("units"), value.get("scale")
        if isinstance(units, int) and isinstance(scale, int) and 0 <= scale <= 12:
            return Decimal(units).scaleb(-scale)
        for key in ("value", "amount", "sum"):
            if key in value:
                return number(value[key])
        return None
    if isinstance(value, float):  # сюда число попасть не должно: JSON разбирается с parse_float=Decimal
        raise bad_body("Сумма пришла дробью с плавающей точкой")
    try:
        found = Decimal(str(value).replace(" ", "").replace(" ", "").replace(",", "."))
    except InvalidOperation:
        return None
    return found if found.is_finite() else None


def when(value: Any) -> datetime | None:
    """Время банка: ISO 8601 или секунды (миллисекунды) с 1970 года. Без пояса — минское."""
    if value is None or value == "":
        return None
    if isinstance(value, int | Decimal):
        stamp = int(value)
        return datetime.fromtimestamp(stamp / 1000 if stamp > 10**11 else stamp, tz=UTC).astimezone(MINSK)
    try:
        found = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo is not None else found.replace(tzinfo=MINSK)


def read_value(data: Any, f: F) -> Any:
    if f.kind == "now":
        return datetime.now(MINSK).isoformat()  # банк не говорит, на какое время остаток: на время ответа
    raw = dig(data, f.path)
    if f.kind == "one":
        return build(raw, f.fields) if isinstance(raw, dict) else f.default
    if f.kind == "many":
        rows = raw if isinstance(raw, list) else []
        return [build(x, f.fields) for x in rows if isinstance(x, dict)]
    if raw is None:
        return f.default
    if f.values:
        return f.values.get(str(raw), f.values.get(str(raw).upper(), f.default))
    if f.kind in ("money", "minor", "rate"):
        value = number(raw)
        if value is None:
            return f.default
        if f.kind == "rate":
            return format(value, "f")
        return f"{q(value / 100 if f.kind == 'minor' else value):.2f}"
    if f.kind == "time":
        moment = when(raw)
        return moment.isoformat() if moment else f.default
    if f.kind == "date":
        if isinstance(raw, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            return raw
        moment = when(raw)
        return moment.date().isoformat() if moment else f.default
    if f.kind == "bool":
        return raw if isinstance(raw, bool) else str(raw).lower() in ("true", "1", "yes", "y")
    if f.kind == "int":
        value = number(raw)
        return int(value) if value is not None else f.default
    if f.kind == "any":
        return raw
    if f.kind == "deep":
        return deep(raw)
    if f.kind == "numbers":
        rows = raw.items() if isinstance(raw, dict) else ()
        return {snake(k): format(n, "f") for k, v in rows if (n := number(v)) is not None}
    if f.kind == "real":
        value = number(raw)
        return float(value) if value is not None else f.default
    return str(raw) if isinstance(raw, str | int | Decimal) else f.default


def deep(value: Any) -> Any:
    """Вложенные подробности банка нашими именами: ключи — snake_case, числа с фиксированной точкой — строкой."""
    if isinstance(value, dict):
        if set(value) == {"units", "scale"}:
            found = number(value)
            return format(found, "f") if found is not None else value
        return {snake(k): deep(v) for k, v in value.items()}
    if isinstance(value, list):
        return [deep(v) for v in value]
    return format(value, "f") if isinstance(value, Decimal) else value


def build(data: Any, fields: Map) -> dict[str, Any]:
    """Объект банка → словарь полей нашей модели. Чего банк не прислал, того в словаре нет."""
    out: dict[str, Any] = {}
    for name, f in fields.items():
        value = read_value(data, f)
        if value is not None:
            out[name] = value
    return out


def outgoing(value: Any, kind: str, values: dict[str, str] | None = None) -> Any:
    """Наше значение → значение банка в запросе."""
    if value is None:
        return None
    if values:
        back = {ours: theirs for theirs, ours in reversed(list(values.items()))}
        return back.get(str(getattr(value, "value", value)), value)
    if kind == "fixed":
        amount = q(value)
        return {"units": int(amount.scaleb(2)), "scale": 2}
    if kind == "minor":
        return int(q(value) * 100)
    if kind == "number":
        return RawNumber(q(value))
    if isinstance(value, Decimal):
        return f"{q(value):.2f}"
    if isinstance(value, datetime | date):
        return value.isoformat()
    return getattr(value, "value", value)


class RawNumber:
    """Сумма числом в JSON без float: в теле запроса она печатается ровно как «1250.50»."""

    def __init__(self, value: Decimal) -> None:
        self.value = value


def dump_body(body: Any) -> bytes:
    """Тело запроса в JSON. Числа-суммы печатаются десятичной записью: float в деньгах не бывает нигде."""
    marks: dict[str, str] = {}

    def plain(node: Any) -> Any:
        if isinstance(node, RawNumber):
            mark = f"@@{len(marks)}:{hashlib.sha256(str(node.value).encode()).hexdigest()[:12]}@@"
            marks[f'"{mark}"'] = f"{node.value:.2f}"
            return mark
        if isinstance(node, dict):
            return {k: plain(v) for k, v in node.items()}
        if isinstance(node, list):
            return [plain(v) for v in node]
        return outgoing(node, "text")

    text = json.dumps(plain(body), ensure_ascii=False)
    for mark, value in marks.items():
        text = text.replace(mark, value)
    return text.encode("utf-8")


@dataclass(frozen=True)
class Out:
    """Поле запроса банка: откуда взять (имя нашего поля), вид и перевод значений."""

    source: str
    kind: str = "text"
    values: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ErrorMap:
    """Где в теле ошибки банка код, текст, поле и подробности; коды банка → общие."""

    root: str = "error"
    code: str = "code"
    text: str = "message"
    at: str = "field"
    info: str = "details"  # «.» — подробности лежат прямо в теле ошибки (problem+json)
    codes: dict[str, str] = field(default_factory=dict)
    fields: dict[str, str] = field(default_factory=dict)  # имена полей банка → наши («sum» → «amount»)
    minor: tuple[str, ...] = ()  # подробности, которые банк присылает в копейках целым числом


# --- провод ------------------------------------------------------------------------------------------------------
class MappedHttpBank:
    """Провод к банку по описанию API. Переходник задаёт поля класса и методы `BankGateway`."""

    name = "bank"
    PREFIX = ""
    AUTH_HEADER, AUTH_PREFIX = "Authorization", "Bearer "
    TRACE_HEADER = ""
    KEY_HEADER = ""
    CHANNEL_HEADER = ""
    ENVELOPE = ""  # путь к данным в успешном ответе: «data»; пусто — данные и есть ответ
    OK_FLAG = ""  # признак успеха в конверте: «ok»; пусто — не проверяется
    ERROR = ErrorMap()
    DOCUMENT: Map = {}

    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str,
        *,
        trace_id: str | None = None,
        channel: str = "agent",
        read_timeout_s: float = 5.0,
        write_timeout_s: float = 10.0,
        clock: Clock | None = None,
    ) -> None:
        self._client = client
        self._token = token
        self.trace_id = trace_id
        self.channel = channel
        self.read_timeout_s = read_timeout_s
        self.write_timeout_s = write_timeout_s
        self.clock = clock or SystemClock()

    def _headers(self, key: str | None) -> dict[str, str]:
        headers = {self.AUTH_HEADER: f"{self.AUTH_PREFIX}{self._token}", "Accept": "application/json"}
        if self.TRACE_HEADER and self.trace_id:
            headers[self.TRACE_HEADER] = self.trace_id
        if self.CHANNEL_HEADER:
            headers[self.CHANNEL_HEADER] = self.channel
        if self.KEY_HEADER and key is not None:
            headers[self.KEY_HEADER] = key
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
        """Запрос к банку. `read` — это чтение, хотя метод и POST (предпроверка): тайм-аут не «статус неизвестен»."""
        write = method != "GET" and not read
        query = {k: outgoing(v, "text") for k, v in (params or {}).items() if v is not None}
        headers = self._headers(key)
        content: bytes | None = None
        if body is not None:
            content = dump_body(body)
            headers["Content-Type"] = "application/json"
        try:
            resp = await self._client.request(
                method,
                self.PREFIX + path,
                params=query or None,
                content=content,
                headers=headers,
                timeout=self.write_timeout_s if write else self.read_timeout_s,
            )
        except httpx.TimeoutException as exc:
            details = {"idempotency_key": key} if key else {}
            code = E.STATUS_UNKNOWN if write else E.BANK_UNAVAILABLE
            raise BankError(code, "Банк не ответил вовремя", details=details) from exc
        except httpx.HTTPError as exc:
            raise BankError(E.BANK_UNAVAILABLE, "Нет связи с банком") from exc
        payload = self._json(resp)
        if resp.status_code >= 400:
            raise self._error(resp.status_code, payload, write=write, key=key)
        if resp.status_code == 204 or not resp.content:
            return None
        return self._payload(payload)

    @staticmethod
    def _json(resp: httpx.Response) -> Any:
        if not resp.content:
            return None
        try:
            return json.loads(resp.content, parse_float=Decimal)
        except ValueError:
            return None

    def _payload(self, payload: Any) -> Any:
        if payload is None:
            raise bad_body()
        if self.OK_FLAG and not (isinstance(payload, dict) and payload.get(self.OK_FLAG) is True):
            # «успех» по HTTP, но банк пишет, что не вышло, — это ошибка, а не данные
            if isinstance(payload, dict) and payload.get(self.OK_FLAG) is False:
                raise self._error(422, payload, write=False, key=None)
            raise bad_body()
        if self.ENVELOPE:
            if not isinstance(payload, dict) or self.ENVELOPE not in payload:
                raise bad_body()
            return payload[self.ENVELOPE]
        return payload

    def _error(self, status: int, payload: Any, *, write: bool, key: str | None) -> BankError:
        """Ошибка банка → общая. Нет понятного кода — решает статус HTTP; 5xx на записи — «статус неизвестен»."""
        root = dig(payload, self.ERROR.root) if self.ERROR.root else payload
        if isinstance(root, dict) and dig(root, self.ERROR.code) is not None:
            raw = str(dig(root, self.ERROR.code))
            code = self.ERROR.codes.get(raw) or (raw if raw in BankErrorCode.__members__ else None)
            if code is not None:
                info = root if self.ERROR.info == "." else dig(root, self.ERROR.info) if self.ERROR.info else None
                text = dig(root, self.ERROR.text) if self.ERROR.text else ""
                at = dig(root, self.ERROR.at) if self.ERROR.at else None
                return BankError(code, str(text or ""), field=self._field(at), details=self._details(info))
        if status == 504:
            return BankError(E.STATUS_UNKNOWN if write else E.BANK_UNAVAILABLE, "Банк не ответил вовремя",
                             details={"idempotency_key": key} if key else {})  # fmt: skip
        if status in BY_STATUS and isinstance(payload, dict):
            return BankError(BY_STATUS[status], "Банк отказал без кода", details={"http_status": status})
        if status >= 500 or status == 429:
            return BankError(E.BANK_UNAVAILABLE, "Банк недоступен", details={"http_status": status})
        return bad_body()

    def _field(self, at: Any) -> str | None:
        if not at:
            return None
        return ".".join(self.ERROR.fields.get(part, part) for part in str(at).split("."))

    def _details(self, info: Any) -> dict[str, Any]:
        """Подробности ошибки нашими именами; числа — строкой с двумя знаками, как в общем контракте."""
        if not isinstance(info, dict):
            return {}
        out: dict[str, Any] = {}
        own = {self.ERROR.code, self.ERROR.text, self.ERROR.at, "type", "title", "status", "detail", "instance"}
        for name, value in info.items():
            if value is None or (self.ERROR.info == "." and name in own):
                continue  # служебные поля тела ошибки — не подробности
            if name in self.ERROR.minor and isinstance(value, int) and not isinstance(value, bool):
                out[self.ERROR.fields.get(name, snake(name))] = f"{q(Decimal(value) / 100):.2f}"
                continue
            found = number(value) if isinstance(value, Decimal | dict) else None
            out[self.ERROR.fields.get(name, snake(name))] = f"{q(found):.2f}" if found is not None else value
        return out

    # --- разбор ответа ----------------------------------------------------------------------------------------
    @staticmethod
    def valid(model: type[T], data: dict[str, Any]) -> T:
        """Наша модель из готовых значений; не сошлось — «ответ банка не по контракту»."""
        try:
            return TypeAdapter(model).validate_python(data)
        except ValidationError as exc:
            raise bad_body() from exc

    def one(self, model: type[T], payload: Any, fields: Map, **extra: Any) -> T:
        if not isinstance(payload, dict):
            raise bad_body()
        return self.valid(model, {**extra, **build(payload, fields)})

    async def rows(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        items: str = "",
        following: str = "",
        cursor: str = "",
        page: str = "",
        first: int = 1,
        total: str = "",
        step: int = 1,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Строки списка как их прислал банк. Список частями собирается целиком: по ссылке на продолжение
        (`following`, `cursor`) или по номеру страницы (`page`, начиная с `first`; `total` — где число страниц; у сдвига
        вместо номера `step` — сколько строк в странице). Число страниц не названо — читаем, пока страницы полные."""
        found: list[dict[str, Any]] = []
        token: Any = None
        size, before, pages = 0, None, None
        short = BankError(E.BANK_UNAVAILABLE, "Список прочитан не целиком", details={"reason": "too_many_pages"})
        for i in range(MAX_PAGES):
            ask = {**(params or {}), **({cursor: token} if token else {}), **({page: first + i * step} if page else {})}
            payload = await self.call("GET", path, params=ask)
            part = dig(payload, items) if items else payload
            if not isinstance(part, list) or not all(isinstance(x, dict) for x in part):
                raise bad_body()
            if page and part and part == before:
                if pages is not None and pages > i:
                    raise short  # страниц, по словам банка, больше, а он присылает одну и ту же
                break  # банк не понимает номера страницы
            found += part
            if not part or len(found) >= limit:
                break
            before, size = part, size or len(part)
            token = dig(payload, following) if following else None
            pages = number(dig(payload, total)) if page and total else None
            more = bool(token and cursor)
            if page:
                more = i + 1 < pages if pages is not None else len(part) >= size
            if not more:
                break
        else:
            raise short  # молча отдать часть списка нельзя: по ней посчитали бы неверный итог
        return found[:limit]

    async def pages(
        self,
        model: type[T],
        path: str,
        *,
        params: dict[str, Any] | None = None,
        items: str = "",
        fields: Map,
        following: str = "",
        cursor: str = "",
        page: str = "",
        first: int = 1,
        total: str = "",
        step: int = 1,
        limit: int = 1000,
        **extra: Any,
    ) -> list[T]:
        """Список наших моделей из строк банка."""
        found = await self.rows(path, params=params, items=items, following=following, cursor=cursor, page=page,
                                first=first, total=total, step=step, limit=limit)  # fmt: skip
        return [self.one(model, row, fields, **extra) for row in found]

    def document(self, payload: Any, draft: PaymentDraftInput | None = None) -> Document:
        """Документ банка → общий. Отпечатка банк не прислал — считаем сами по подписываемым полям."""
        if not isinstance(payload, dict):
            raise bad_body()
        found = build(payload, self.DOCUMENT)
        found.setdefault("created_at", self.clock.now().isoformat())
        if draft is not None and "fields" not in found:
            found["fields"] = draft.model_dump(mode="json")
        if "amount" not in found and isinstance(found.get("fields"), dict):
            found["amount"] = found["fields"].get("amount")
        found.setdefault("fingerprint", own_fingerprint(found))
        return self.valid(Document, found)

    @staticmethod
    def only(patch: dict[str, Any], body: dict[str, Out]) -> None:
        """Правят только поля платежа: статус, отпечаток и чужие поля банк не увидит даже по ошибке."""
        known = {out.source for out in body.values()} - {"expected_fingerprint"}
        for name in patch:
            if name not in known:
                raise BankError(E.INVALID_REQUISITES, "Это поле не правится", field=name,
                                details={"reason": "unexpected_field"})  # fmt: skip

    @staticmethod
    def precheck(draft: PaymentDraftInput, found: dict[str, Any]) -> dict[str, Any]:
        """Чего банк не посчитал в предпроверке, досчитывает код в Decimal."""
        fee = Decimal(str(found.get("fee") or Z))
        total = Decimal(str(found.get("total_debit") or draft.amount + fee))
        available = Decimal(str(found.get("available") or Z))
        after = Decimal(str(found.get("available_after") or available - total))
        lack = Decimal(str(found.get("shortfall") or max(total - available, Z)))
        mine = {"fee": fee, "total_debit": total, "available": available, "available_after": after, "shortfall": lack}
        return {**found, **mine, "account_id": draft.from_account_id}

    def fill(self, fields: dict[str, Out], values: dict[str, Any]) -> dict[str, Any]:
        """Тело запроса банка из наших значений; чего нет — того в теле нет."""
        body: dict[str, Any] = {}
        for path, out in fields.items():
            value = outgoing(dig(values, out.source), out.kind, out.values)
            if value is not None:
                plant(body, path, value)
        return body


def snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name).lower()


# --- чего банк не умеет сам: то же самое из того, что у него есть ------------------------------------------------
def day_start(day: date) -> str:
    """Начало дня по Минску с часовым поясом: банки, которым нужно время, день без пояса не принимают."""
    return f"{day.isoformat()}T00:00:00+03:00"


def day_end(day: date) -> str:
    """Последний миг дня по Минску: подходит и банку, который конец включает, и банку, который не включает."""
    return f"{day.isoformat()}T23:59:59.999999+03:00"


def same_day(rows: Iterable[Transaction], date_from: date, date_to: date) -> list[Transaction]:
    return [t for t in rows if date_from <= t.booked_at.astimezone(MINSK).date() <= date_to]


def pick_transactions(
    rows: list[Transaction],
    *,
    query: str | None = None,
    direction: str | None = None,
    counterparty_id: str | None = None,
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
) -> list[Transaction]:
    """Отбор, которого нет у банка: по слову, направлению, контрагенту и сумме."""
    word = (query or "").strip().lower().replace("ё", "е")

    def fits(t: Transaction) -> bool:
        text = f"{t.counterparty_name} {t.purpose}".lower().replace("ё", "е")
        return (
            (not word or word in text)
            and (direction is None or t.direction == direction)
            and (counterparty_id is None or t.counterparty_id == counterparty_id)
            and (amount_min is None or t.amount >= amount_min)
            and (amount_max is None or t.amount <= amount_max)
        )

    return [t for t in rows if fits(t)]


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-zа-я0-9]+", (text or "").lower().replace("ё", "е")) if len(w) > 1]


SKIP_WORDS = frozenset({"ооо", "оао", "зао", "одо", "чуп", "уп", "ип", "чтуп", "унп"})


def score(query: str, cp: Counterparty) -> tuple[float, str]:
    """Сходство слов человека с карточкой контрагента: банк поиска не даёт — сравнивает переходник."""
    compact = re.sub(r"\s", "", query)
    if cp.unp and compact == cp.unp:
        return 1.0, "unp"
    if compact.upper() == cp.iban:
        return 1.0, "iban"
    said = [w for w in _words(query) if w not in SKIP_WORDS]
    names = [w for w in _words(cp.name) if w not in SKIP_WORDS]
    if not said or not names:
        return 0.0, "name"

    def near(w: str, n: str) -> float:
        stem = w[: max(3, len(w) - 2)]
        if w == n or (len(stem) >= 3 and n.startswith(stem)):
            return 1.0
        return difflib.SequenceMatcher(None, w, n).ratio()

    marks = [max(near(w, n) for n in names) for w in said]
    worst = min(marks)
    return (round(min(0.99, worst), 2) if worst >= 0.8 else round(worst * 0.5, 2)), "name"


def rank(query: str, found: list[Counterparty], limit: int) -> list[CounterpartyMatch]:
    """Похожие контрагенты по убыванию сходства. Пустой запрос — весь справочник."""
    if not query.strip():
        return [CounterpartyMatch(counterparty=cp, score=1.0) for cp in found[:limit]]
    rated = [(score(query, cp), cp) for cp in found]
    good = sorted((r for r in rated if r[0][0] >= 0.8), key=lambda r: -r[0][0])
    return [CounterpartyMatch(counterparty=cp, score=s, matched_by=by) for (s, by), cp in good[:limit]]  # type: ignore[arg-type]


def own_fingerprint(data: dict[str, Any]) -> str:
    """Банк не отдаёт отпечаток документа: считает переходник по подписываемым полям — правка меняет отпечаток."""
    keys = ("id", "type", "amount", "currency", "fields", "payee", "details")
    return fingerprint_of({k: data.get(k) for k in keys})


class LocalReports:
    """Отчёты, которых у банка нет: считает общий код проекта (`apps/common/money_reports.py`) по строкам выписки."""

    clock: Clock

    async def _account(self, account_id: str) -> Account:
        for acc in await self.list_accounts():  # type: ignore[attr-defined]
            if acc.id == account_id:
                return acc
        raise BankError(E.NOT_FOUND, "Счёт не найден", details={"entity": "account"})

    async def _main(self) -> Account:
        accounts = [a for a in await self.list_accounts() if a.currency == Currency.BYN]  # type: ignore[attr-defined]
        if not accounts:
            raise BankError(E.NOT_FOUND, "Нет счёта в BYN", details={"entity": "account"})
        return next((a for a in accounts if a.is_default), accounts[0])

    async def _rows(self, account_id: str, date_from: date, date_to: date) -> list[Transaction]:
        rows = await self.list_transactions(account_id, date_from, date_to, limit=1000)  # type: ignore[attr-defined]
        return sorted(rows, key=lambda t: t.booked_at)

    @staticmethod
    def _period(date_from: date, date_to: date) -> None:
        if date_from > date_to:
            raise BankError(E.INVALID_REQUISITES, "Начало периода позже конца", field="date_from",
                            details={"reason": "format"})  # fmt: skip

    async def _edges(self, acc: Account, date_from: date, date_to: date) -> tuple[list[Transaction], Decimal, Decimal]:
        """Строки периода, остаток на начало и на конец: от сегодняшнего остатка назад."""
        self._period(date_from, date_to)
        balance: Balance = await self.get_balance(acc.id)  # type: ignore[attr-defined]
        rows = await self._rows(acc.id, date_from, max(date_to, self.clock.today()))

        def signed(t: Transaction) -> Decimal:
            return t.amount if t.direction == "credit" else -t.amount

        later = [t for t in rows if t.booked_at.astimezone(MINSK).date() > date_to]
        inside = same_day(rows, date_from, date_to)
        closing = q(balance.balance - sum((signed(t) for t in later), Z))
        return inside, q(closing - sum((signed(t) for t in inside), Z)), closing

    async def get_statement(self, account_id: str, date_from: date, date_to: date) -> Statement:
        acc = await self._account(account_id)
        rows, opening, closing = await self._edges(acc, date_from, date_to)
        return Statement(
            account_id=acc.id,
            currency=acc.currency,
            date_from=date_from,
            date_to=date_to,
            opening_balance=opening,
            closing_balance=closing,
            turnover_debit=q(sum((t.amount for t in rows if t.direction == "debit"), Z)),
            turnover_credit=q(sum((t.amount for t in rows if t.direction == "credit"), Z)),
            transactions=rows,
            generated_at=self.clock.now(),
        )

    async def list_transactions_by_category(
        self, account_id: str, date_from: date, date_to: date, category: str, *, limit: int = 500
    ) -> list[Transaction]:
        await self._account(account_id)
        rows = [t for t in await self._rows(account_id, date_from, date_to) if t.category == category]
        return sorted(rows, key=lambda t: t.booked_at, reverse=True)[:limit]

    async def list_documents_by_type(self, doc_type: str, *, status: Any = None, limit: int = 50) -> list[Document]:
        found = await self.list_documents(status=status, limit=500)  # type: ignore[attr-defined]
        return [d for d in found if d.type == doc_type][:limit]

    async def get_statement_report(
        self,
        account_id: str,
        date_from: date,
        date_to: date,
        *,
        word: str | None = None,
        direction: str | None = None,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
    ) -> StatementReport:
        acc = await self._account(account_id)
        rows, opening, closing = await self._edges(acc, date_from, date_to)
        profile = await self.get_profile()  # type: ignore[attr-defined]
        digest = hashlib.sha256(f"{account_id}|{date_from}|{date_to}|{word}|{direction}".encode()).hexdigest()
        return money_reports.statement_report(
            number=f"В-{self.clock.today():%Y%m%d}-{digest[:6].upper()}",
            account_id=acc.id,
            iban=acc.iban,
            currency=acc.currency,
            owner_name=profile.name,
            owner_unp=profile.unp,
            bank_name="",
            date_from=date_from,
            date_to=date_to,
            rows=rows,
            opening_balance=opening,
            closing_balance=closing,
            generated_at=self.clock.now(),
            word=word,
            direction=direction,
            amount_min=amount_min,
            amount_max=amount_max,
        )

    async def get_spending_report(self, date_from: date, date_to: date, group_by: str = "category") -> SpendingReport:
        self._period(date_from, date_to)
        rows = await self._rows((await self._main()).id, date_from, date_to)
        return money_reports.spending_report(rows, date_from, date_to, group_by)

    async def get_spending_trends(self, month: date | None = None) -> TrendReport:
        start = ml.month_start(month or money_reports.last_full_month(self.clock.today()))
        rows = await self._rows((await self._main()).id, ml.add_months(start, -3), self.clock.today())
        return money_reports.trend_report(rows, start)

    async def get_monthly_flows(self, date_from: date, date_to: date) -> MonthlyReport:
        self._period(date_from, date_to)
        rows = await self._rows((await self._main()).id, date_from, date_to)
        return money_reports.monthly_report(rows, date_from, date_to)


class Fallbacks:
    """Замены для точек, которых нет в API: то же самое, собранное из соседних точек. Каждая замена названа в GAPS."""

    async def balance_from_accounts(self, account_id: str) -> Balance:
        for acc in await self.list_accounts():  # type: ignore[attr-defined]
            if acc.id == account_id:
                if acc.balance is None:
                    raise not_in_api("get_balance")
                return acc.balance
        raise BankError(E.NOT_FOUND, "Счёт не найден", details={"entity": "account"})

    async def counterparty_from_list(self, counterparty_id: str) -> Counterparty:
        for m in await self.search_counterparties("", limit=1000):  # type: ignore[attr-defined]
            if m.counterparty.id == counterparty_id:
                return m.counterparty
        raise BankError(E.NOT_FOUND, "Контрагент не найден", details={"entity": "counterparty"})

    async def document_from_list(self, document_id: str) -> Document:
        for doc in await self.list_documents(limit=1000):  # type: ignore[attr-defined]
            if doc.id == document_id:
                return doc
        raise BankError(E.NOT_FOUND, "Документ не найден", details={"entity": "document"})

    async def limits_unknown(self, account_id: str) -> Limits:
        """Лимитов в API нет: помощник о них молчит, а не выдумывает."""
        await self.get_balance(account_id)  # type: ignore[attr-defined]
        return Limits(account_id=account_id)

    async def precheck_locally(self, draft: PaymentDraftInput) -> Precheck:
        """Предпроверки в API нет: остаток — у банка, комиссию банк заранее не называет (`fee_known` — нет)."""
        bal: Balance = await self.get_balance(draft.from_account_id)  # type: ignore[attr-defined]
        await self.get_counterparty(draft.counterparty_id)  # type: ignore[attr-defined]
        after = q(bal.available - draft.amount)
        return Precheck(
            fee=Z,
            fee_known=False,
            total_debit=draft.amount,
            account_id=draft.from_account_id,
            available=bal.available,
            available_after=after,
            shortfall=-after if after < 0 else Z,
        )


def describe_methods(gateway: type) -> dict[str, str]:
    """Что умеет переходник: метод → «банк», «замена» или «нет в API». Пишет заготовка, читает договорной набор."""
    return dict(getattr(gateway, "COVERAGE", {}))


def body_of(model: BaseModel) -> dict[str, Any]:
    """Поля нашей модели для тела запроса: деньги и даты остаются Decimal и date — переводит `outgoing`."""
    return {k: v for k, v in model.model_dump().items() if v is not None}


Handler = Callable[..., Any]
WEEK = timedelta(days=7)
