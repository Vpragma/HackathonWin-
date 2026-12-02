"""Обёртка шлюза банка: каждый вызов — событие журнала `bank_response`, чтение повторяется при недоступности.

Оркестратор и операции работают только с этой обёрткой. Через неё видно, что и когда спросили у банка,
сколько это заняло и что пришло, а каждый факт ответа ссылается на своё событие (`source_event_id`).
Методов подписи у обёртки нет, как и у `BankGateway`.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from apps.agent.gateway.names import refine_matches
from apps.agent.gateway.wire_log import OPERATION
from apps.agent.obs.journal import TraceLog
from apps.common.bank import DRAFT_METHODS, READ_METHODS, BankError, BankErrorCode, BankGateway
from apps.common.bank_caps import CAPS_READ_METHODS, BankCapabilities
from apps.common.bank_money import MONEY_READ_METHODS
from apps.common.bank_wave2 import WAVE2_READ_METHODS

# payee_variants — все известные счета контрагента (банк из ТЗ, apps/agent/gateway/bank_tz.py): только чтение
ALL_READ = READ_METHODS | WAVE2_READ_METHODS | MONEY_READ_METHODS | CAPS_READ_METHODS | {"payee_variants"}
# set_favorite — признак «избранное» у документа (банк из ТЗ): денег не двигает, ставится после «да» человека
EXTRA_WRITES = frozenset({"set_favorite"})
# Вызовы с платежом: обязательные поля банка дополняет ход (apps/agent/core/bank_caps.py), операции о них не знают
COMPLETED = frozenset({"precheck_payment", "create_payment_draft"})
NOT_IN_API = "not_in_api"  # переходник: такой точки у банка нет (adapter_kit.not_in_api) — повторять незачем
# Чем может кончиться чтение, без которого платёж всё равно готовится: данных нет или банк их сейчас не отдал
GONE = frozenset({BankErrorCode.BANK_UNAVAILABLE, BankErrorCode.STATUS_UNKNOWN, BankErrorCode.NOT_FOUND})
CREATES = frozenset({"create_payment_draft", "create_document"})


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def learn_names(labeler: Any, result: Any) -> None:
    """Запомнить имена, УНП и счета из ответа банка до записи события: журнал увидит уже метки."""
    if labeler is None or result is None:
        return
    items = result if isinstance(result, list | tuple) else [result]
    for item in items:
        cp = getattr(item, "counterparty", None)  # CounterpartyMatch
        if cp is not None and hasattr(cp, "iban"):
            labeler.register_counterparty(cp.name, cp.unp, cp.iban)
            continue
        if hasattr(item, "bic") and hasattr(item, "iban") and hasattr(item, "name"):  # Counterparty
            labeler.register_counterparty(item.name, item.unp, item.iban)
            continue
        payee = getattr(item, "payee", None)  # Document
        if payee is not None and hasattr(payee, "iban"):
            labeler.register_counterparty(payee.name, payee.unp, payee.iban)
        payer = getattr(item, "payer", None)
        if payer is not None and getattr(payer, "iban", None):
            labeler.label("iban", payer.iban)
        name = getattr(item, "counterparty_name", None)  # Transaction
        if name:
            labeler.label("counterparty", name)
        if hasattr(item, "iban") and hasattr(item, "currency") and not hasattr(item, "bic"):  # Account
            labeler.label("iban", item.iban)
        if hasattr(item, "short_name") and hasattr(item, "unp"):  # ClientProfile
            labeler.label("client", item.name)
            labeler.label("unp", item.unp)


# Названия, которые человек придумал сам («Аренда — Ковалёв»): имя внутри такого названия справочник может не знать,
# поэтому слова с большой буквы в нём закрываются целиком. На сами данные это не влияет — только на запись в журнал.
OWN_TITLES = frozenset({"PaymentTemplate", "PaymentSchedule", "Reminder", "AssistantRule"})
OWN_WORDS = frozenset({"title", "purpose", "text", "note"})
MAX_ITEMS = 12
MAX_BRIEF = 1200


def _scalar(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return f"{value:.2f}" if value == value.quantize(Decimal("0.01")) else format(value, "f")
    if isinstance(value, date):  # datetime — тоже: в ISO есть сама дата
        return value.isoformat()
    if hasattr(value, "value") and isinstance(value.value, str):  # перечисления
        return value.value
    if isinstance(value, bool | int | float | str):
        return str(value)
    return None


def _flat(model: BaseModel, depth: int = 0) -> str:
    """Поля ответа банка строкой: суммы, даты, статусы, номера — то, на что ссылаются факты ответа.

    Имена, УНП и счета здесь в открытом виде, но в журнал строка попадает только через обезличивание.
    """
    parts: list[str] = []
    for name in type(model).model_fields:
        value = getattr(model, name)
        if isinstance(value, BaseModel):
            if depth < 1:
                parts.append(f"{name}: {{{_flat(value, depth + 1)}}}")
            continue
        if isinstance(value, list | dict):
            continue
        text = _scalar(value)
        if text and name in OWN_WORDS and type(model).__name__ in OWN_TITLES:
            from apps.agent.core.intent import hide_names

            text = hide_names(f"— {text}").removeprefix("— ")
        if text not in (None, ""):
            parts.append(f"{name}={text}")
    return ", ".join(parts)


def brief_of(result: Any) -> str:
    """Краткий результат вызова банка для журнала: каждая цифра ответа, на которую ссылается факт, — здесь."""
    if isinstance(result, list):
        head = f"записей: {len(result)}"
        items = [_flat(x) if isinstance(x, BaseModel) else str(x) for x in result[:MAX_ITEMS]]
        more = f"; ещё {len(result) - MAX_ITEMS}" if len(result) > MAX_ITEMS else ""
        text = head + ("; " + "; ".join(f"[{x}]" for x in items) if items else "") + more
    elif isinstance(result, BaseModel):
        text = f"{type(result).__name__}: {_flat(result)}"
    else:
        text = type(result).__name__
    return text[:MAX_BRIEF]


def _like_name(query: str, result: list[Any]) -> bool:
    """Похож ли запрос на имя того, кого нашёл банк: общая основа слова, опечатка в букву или начало названия."""
    from apps.agent.tools.payee_match import _distance_le1, normalize, stem_forms

    said = [w for w in normalize(query).split() if len(w) >= 3]
    if not said or re.search(r"\d", query):
        return True
    for m in result:
        names = [w for w in normalize(m.counterparty.name).split() if len(w) >= 3]
        names.append("".join(w for w in names if w not in ("ооо", "чуп", "чуо", "ип")))
        for s in said:
            for n in names:
                if s == n or stem_forms(s) & stem_forms(n) or (len(s) >= 5 and len(n) >= 5 and _distance_le1(s, n)):
                    return True
                if len(s) >= 5 and (n.startswith(s[:5]) or s.startswith(n[:5]) and len(n) >= 5):
                    return True
    return False


class JournaledGateway:
    """Тот же интерфейс `BankGateway`, но с журналом и повтором чтения."""

    def __init__(
        self,
        inner: BankGateway,
        log: TraceLog,
        *,
        read_attempts: int = 3,
        backoff_s: tuple[float, ...] = (0.2, 0.6),
        step: str | None = None,
        parent_id: str | None = None,
        calls: list[tuple[str, dict[str, Any]]] | None = None,
        event_ids: set[str] | None = None,
    ) -> None:
        self._inner = inner
        self._log = log
        self.read_attempts = max(1, read_attempts)
        self.backoff_s = backoff_s
        self.step = step
        self.parent_id = parent_id
        self.last_event_id: str | None = None
        # общий для всех шагов запроса список вызовов: по нему ищут повторы и считают цепочку
        self.calls: list[tuple[str, dict[str, Any]]] = calls if calls is not None else []
        # события этого хода: по ним видно, прочитано ли сейчас или ходом раньше (операция поиска получателя)
        self.event_ids: set[str] = event_ids if event_ids is not None else set()
        self.caps: BankCapabilities | None = None  # возможности банка: ставит ход (core/bank_caps.py)
        self.filler: Any = None  # заполняет обязательные поля платежа; у прямых вызовов его нет
        self.guard: Any = None  # второй документ о том же — только по слову человека (core/again.py)
        # документы этого разговора: отменить или очистить можно только их (банк из ТЗ, запись человека 02.12 13:35).
        # None — проверки нет (свои банки ведут её операцией отмены и её вопросами)
        self.owned: Callable[[], set[str]] | None = None

    def for_step(self, step: str | None, parent_id: str | None) -> JournaledGateway:
        """Отдельный вид на тот же банк для одного шага: параллельные шаги не путают свои события."""
        view = JournaledGateway(
            self._inner,
            self._log,
            read_attempts=self.read_attempts,
            backoff_s=self.backoff_s,
            step=step,
            parent_id=parent_id,
            calls=self.calls,
            event_ids=self.event_ids,
        )
        view.caps, view.filler, view.guard, view.owned = self.caps, self.filler, self.guard, self.owned
        return view

    async def tracked(self, name: str, *args: Any, **kwargs: Any) -> tuple[Any, str | None]:
        """Вызов и номер его события журнала — для `Fact.source_event_id`."""
        if name not in ALL_READ and name not in DRAFT_METHODS and name not in EXTRA_WRITES:
            raise AttributeError(name)
        holder: dict[str, str | None] = {}
        result = await self._call(name, getattr(self._inner, name), args, kwargs, holder)
        return result, holder.get("event_id")

    async def audit(self, event: str, document_id: str | None = None, amount: str | None = None,
                    payee: str | None = None, actor: str | None = None) -> None:
        """Событие аудита в журнале действий банка (у банка из ТЗ); у других банков такой записи нет — ничего."""
        inner = getattr(self._inner, "audit", None)
        if inner is not None:
            await inner(event, document_id, amount, payee, actor)

    def __getattr__(self, name: str) -> Callable[..., Awaitable[Any]]:
        if name not in ALL_READ and name not in DRAFT_METHODS and name not in EXTRA_WRITES:
            raise AttributeError(name)
        method = getattr(self._inner, name)

        async def call(*args: Any, **kwargs: Any) -> Any:
            return await self._call(name, method, args, kwargs)

        return call

    async def optional(self, name: str, *args: Any, default: Any = None, **kwargs: Any) -> tuple[Any, str | None, bool]:
        """Чтение, без которого можно обойтись: (данные, событие, дал ли банк). Точки у банка нет или он не ответил —
        `default` и False: проверка честно помечается «не проверено», а дело продолжается. Отказ в доступе — ошибка."""
        try:
            result, event = await self.tracked(name, *args, **kwargs)
        except BankError as err:
            if err.code not in GONE:
                raise
            return default, self.last_event_id, False
        return result, event, True

    def _http_requests(self, name: str) -> None:
        """Запросы к API банка — каждый отдельной записью журнала: метод, путь, `X-Request-ID`, код ответа, время.
        Список ведёт переходник (банк из ТЗ: `exchanges`); в пути — шаблон без номеров клиента и счёта."""
        taken = getattr(self._inner, "exchanges", None)
        if not taken:
            return
        rows, taken[:] = list(taken), []
        for x in rows:
            status = int(x.get("status") or 0)
            ok = 200 <= status < 400
            self._log.emit(
                "bank_response",
                "bank",
                tool="http_request",
                step=self.step,
                parent_id=self.parent_id,
                input={"method": x.get("method"), "path": x.get("route"), "request_id": x.get("request_id"),
                       "http_status": status, "operation": name},
                status="ok" if ok else "error",
                error_code=None if ok else (f"HTTP_{status}" if status else "NO_ANSWER"),
                duration_ms=int(x.get("ms") or 0),
                result_brief=f"{x.get('method')} {x.get('route')} → {status if status else 'нет ответа'}",
            )  # fmt: skip

    async def directory(self) -> list[Any]:
        """Справочник клиента целиком — чтобы код нашёл имя получателя в самой реплике (apps/agent/core/payees.py).
        Имена таблица меток не заучивает: иначе опечатка («Кавалёву») сама стала бы меткой Ковалёва и вопрос
        «вы имели в виду…» не прозвучал бы. В журнале — обычное событие обращения к банку, без имён."""
        found = await self._call(
            "search_counterparties", self._inner.search_counterparties, ("",), {"limit": 100}, learn=False
        )
        return [m.counterparty for m in found]

    async def _call(
        self,
        name: str,
        method: Callable[..., Awaitable[Any]],
        args: tuple,
        kwargs: dict,
        holder: dict[str, str | None] | None = None,
        learn: bool = True,
    ) -> Any:
        if name == "cancel_draft" and self.owned is not None:
            target = str(args[0] if args else kwargs.get("document_id", ""))
            if target not in self.owned():
                # чужой или исходный документ (как № 20095233 из данных банка) помощник не трогает никогда
                self._log.emit("policy_check", "policy", tool="cancel_draft", step=self.step, status="error",
                               error_code="NOT_THIS_TALK", input={"document_id": target},
                               result_brief="документ не из этого разговора: отмена и очистка запрещены")  # fmt: skip
                raise BankError(BankErrorCode.ACCESS_DENIED, "Документ создан не в этом разговоре",
                                details={"reason": "not_this_talk", "document_id": target})  # fmt: skip
        guard = self.guard if name in CREATES and args else None
        if guard is not None:
            await guard.before(name, args[0], self)
        if self.filler is not None and name in COMPLETED and args:
            args = (await self.filler.fill(name, args[0], self), *args[1:])
        params = {f"arg{i}": _plain(a) for i, a in enumerate(args)} | {k: _plain(v) for k, v in kwargs.items()}
        self.calls.append((name, params))
        attempts = self.read_attempts if name in ALL_READ else 1
        status_attempts = 2 if name in ("get_document", "list_documents") else 1
        for attempt in range(1, attempts + 1):
            started = time.perf_counter()
            mark = OPERATION.set(name)
            try:
                result = await method(*args, **kwargs)
            except BankError as err:
                ms = int((time.perf_counter() - started) * 1000)
                absent = (err.details or {}).get("reason") == NOT_IN_API
                retry = not absent and (
                    (err.code is BankErrorCode.BANK_UNAVAILABLE and attempt < attempts)
                    or (err.code is BankErrorCode.STATUS_UNKNOWN and attempt < status_attempts)
                )
                ev = self._log.emit(
                    "bank_response",
                    "bank",
                    tool=name,
                    step=self.step,
                    parent_id=self.parent_id,
                    input=params,
                    status="error",
                    error_code=err.code.value,
                    duration_ms=ms,
                    result_brief=(f"попытка {attempt}: {err.message}" + (", повторяю" if retry else ""))[:300],
                )
                self.last_event_id = ev.event_id
                self.event_ids.add(ev.event_id)
                if holder is not None:
                    holder["event_id"] = ev.event_id
                if self.filler is not None and name in COMPLETED and (need := self.filler.needed(err)) is not None:
                    raise need from err  # банку не хватает поля: вопрос человеку, а не ошибка
                if not retry:
                    # число попыток — в разбор ошибки: «Попыток связаться: 3»
                    err.details = {**err.details, "attempts": attempt}
                if retry:
                    await asyncio.sleep(
                        self.backoff_s[min(attempt - 1, len(self.backoff_s) - 1)] if self.backoff_s else 0
                    )
                    continue
                raise
            finally:
                OPERATION.reset(mark)
                self._http_requests(name)
            ms = int((time.perf_counter() - started) * 1000)
            if name == "search_counterparties" and args:
                # банк мог «уверенно» найти не того по одному общему слову — такие совпадения отбрасываем
                result = refine_matches(str(args[0]), result)
            if guard is not None:
                guard.after(name, args[0], result)
            if learn:
                learn_names(self._log.labeler, result)
            if learn and name == "search_counterparties" and result and self._log.labeler is not None and args:
                # запрос, по которому банк нашёл контрагентов, — тоже часть имени: в журнал — меткой
                query = str(args[0]).strip()
                if query and self._log.labeler.mask_text(query) == query and _like_name(query, result):
                    self._log.labeler.label("counterparty", query)
            ev = self._log.emit(
                "bank_response",
                "bank",
                tool=name,
                step=self.step,
                parent_id=self.parent_id,
                input=params,
                duration_ms=ms,
                result_brief=(f"с попытки {attempt}: " if attempt > 1 else "")
                + (brief_of(result) if learn else f"справочник целиком, записей: {len(result)}"),
            )
            self.last_event_id = ev.event_id
            self.event_ids.add(ev.event_id)
            if holder is not None:
                holder["event_id"] = ev.event_id
            return result
        raise BankError(BankErrorCode.BANK_UNAVAILABLE, "Банк не ответил")  # pragma: no cover
