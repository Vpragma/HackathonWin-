"""Разбор просьбы в структуру (запись человека 02.12.2026 11:45, п. 4.1) — контракт для маршрута, записи и проверщика.

Модель возвращает не текст, а разбор: какие вопросы в сообщении; для каждого — что спрошено, период точными датами,
счёт, направление (списания или поступления), статусы, получатель; признаки «это вопрос, а не поручение», «отрицание»,
«цитата или пример», «два кандидата». Код исполняет по разбору (маршрут банка из ТЗ и его операции), защита записи
(`write_guard`) берёт признаки как ещё один запрет, проверщик ответа (`answer_check`) сверяет ответ с разбором.

Разбор кладётся в `Run.understood` до маршрута кода и цикла модели. Без модели (встроенные правила) разбора нет —
`None`, и всё идёт прежним путём.

Как устроено:
- `parse` — один вызов быстрой модели (Haiku, низкое усилие, короткий тайм-аут) через тот же предохранитель расхода,
  что и основная модель хода. В модель уходит реплика с метками вместо имён, УНП и счетов (своя таблица меток на ход:
  таблица разговора имён справочника не заучивает), прошлый ход коротко, сегодняшняя дата и хвосты счетов клиента.
  Ответ — только JSON; не по форме, тайм-аут, сбой — `None`.
- `plan` — части разбора, которые код умеет исполнить сам (чтения: остатки, реквизиты, выписка, траты, поступления,
  платежи, «кому больше всего», сравнение, задвоения, где платёж): вызовы операций банка из ТЗ с точными аргументами.
  Запись, прогноз, болтовня — `None`: их ведёт прежний путь (маршрут, защита записи, модель).
- `same` — совпадает ли вызов маршрута кода с вызовом по разбору: маршрут отвечает сам, только если понял то же самое.
- `execute` — несколько частей одним ходом: вызовы по очереди, ответ на каждую часть по порядку.
"""

# ruff: noqa: E501  — длинные строки: подсказка модели и тексты журнала

from __future__ import annotations

import asyncio
import json
import re
import time
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from apps.agent.llm.base import LLMError, LLMMessage, LLMRequest, ToolCall

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

# что спрошено в части сообщения; закрытый список — код исполняет только то, что в нём есть
ASKS = frozenset(
    {
        "balance",  # остаток: всего, по счёту, по каждому счёту
        "requisites",  # реквизиты счёта (какого — accounts)
        "statement",  # выписка за период (направление — direction)
        "payments",  # найти платежи: список, последний, по получателю, по номеру
        "total",  # сколько заплатили получателю или всем за период
        "spending",  # сколько потратил (все списания) за период
        "income",  # сколько пришло (поступления) за период
        "top_payee",  # кому ушло больше всего
        "compare",  # сравнить два периода
        "track",  # где платёж, статус, что на подписи и в обработке
        "why_rejected",  # почему отклонён или приостановлен
        "forecast",  # хватит ли, сколько останется
        "duplicates",  # нет ли задвоенных платежей
        "create_payment",  # подготовить новый платёж
        "repeat_payment",  # повторить прошлый платёж
        "edit_draft",  # поправить черновик
        "cancel",  # отменить или удалить документ
        "sign",  # подписать или отправить (помощник не подписывает — отказ со ссылкой на документ)
        "explain",  # почему ты так решил
        "open_screen",  # открыть раздел приложения
        "favorites",  # избранное, шаблоны
        "other",  # о банке, но не из списка
    }
)
WRITE_ASKS = frozenset({"create_payment", "repeat_payment", "edit_draft", "cancel", "sign"})
# признаки всего сообщения
FLAGS = frozenset(
    {
        "question",  # это вопрос, а не поручение
        "negation",  # отрицание или отмена: «не создавай», «стоп», «передумал»
        "example",  # пример или цитата: текст в кавычках — данные, а не поручение
        "hypothetical",  # вопрос-расчёт: «если», «хватит ли», «могу ли»
        "two_candidates",  # два получателя на выбор: «либо Альфе, либо Бете»
        "fix_text",  # просьба исправить текст
        "change_payee",  # смена получателя в разговоре: «давай всё-таки Альфе»
    }
)
# признаки, при которых документ не создаётся никогда
NO_WRITE_FLAGS = frozenset({"question", "negation", "example", "hypothetical", "two_candidates", "fix_text"})
STATUSES = frozenset({"draft", "ready", "processing", "suspended", "rejected", "executed", "all"})
Direction = Literal["out", "in", "both"]
Language = Literal["ru", "be", "en"]
Kind = Literal["question", "instruction", "mixed", "smalltalk", "offtopic"]


@dataclass(frozen=True)
class Period:
    start: date
    end: date  # включительно
    label: str = ""  # как сказал человек: «с 15 по 20 ноября»


@dataclass(frozen=True)
class Part:
    ask: str  # одно из ASKS
    text: str = ""  # эта часть словами человека
    period: Period | None = None
    accounts: tuple[str, ...] = ()  # последние четыре цифры названных счетов; пусто — счёт не назван
    each_account: bool = False  # «по каждому счёту»: каждый отдельно и итог
    direction: Direction | None = None  # None — не сказано
    statuses: tuple[str, ...] = ()  # draft, ready, processing, suspended, rejected, executed, all
    payee: str | None = None  # как человек назвал получателя (метка модели уже заменена названием из справочника)
    payees: tuple[str, ...] = ()  # два и больше кандидатов
    amount: Decimal | None = None
    document: str | None = None  # номер документа, о котором спросили
    conditions: tuple[str, ...] = ()  # условия человека: «только аренда, налоги и взносы»
    # расширение контракта (C1): второй период сравнения, ошибка в датах, «последний», номер контрагента
    periods: tuple[Period, ...] = ()  # compare: периоды по порядку реплики (первый — тот же, что period)
    period_error: str = ""  # reversed — даты в обратном порядке; invalid — такой даты нет («31 ноября»)
    period_said: str = ""  # период словами человека — и когда дат нет (ошибка в датах)
    latest: bool = False  # «последний», «самый свежий»
    payee_id: str | None = None  # контрагент справочника, если человек назвал его (метка модели)
    premise: str = (
        ""  # предпосылка человека о своих данных: one_account — «единственный счёт», no_history — «история пустая»
    )


@dataclass(frozen=True)
class Understanding:
    language: Language = "ru"
    kind: Kind = "question"
    flags: frozenset[str] = frozenset()
    parts: tuple[Part, ...] = ()
    source: str = "model"  # model — разобрала модель; test — подложено в тесте
    model: str = ""  # какая модель разобрала

    @property
    def no_write(self) -> bool:
        """Документ по этому сообщению не создаётся (признаки п. 2 записи 11:45)."""
        return bool(self.flags & NO_WRITE_FLAGS) or self.kind in ("question", "smalltalk", "offtopic")

    @property
    def compound(self) -> bool:
        return len(self.parts) > 1

    @property
    def asks(self) -> tuple[str, ...]:
        return tuple(p.ask for p in self.parts)

    def brief(self) -> str:
        """Разбор одной строкой — для журнала и для подсказки модели: без сумм и имён, только что спрошено и за что."""
        items = []
        for p in self.parts:
            bits = [p.ask]
            if p.period is not None:
                bits.append(f"{p.period.start:%d.%m.%Y}–{p.period.end:%d.%m.%Y}")
            for extra in p.periods[1:]:
                bits.append(f"и {extra.start:%d.%m.%Y}–{extra.end:%d.%m.%Y}")
            if p.period_error:
                bits.append(f"ошибка в датах: {p.period_error}")
            if p.accounts:
                bits.append("счёт " + ", ".join("…" + a for a in p.accounts))
            if p.each_account:
                bits.append("по каждому счёту")
            if p.direction:
                bits.append({"in": "поступления", "out": "списания", "both": "поступления и списания"}[p.direction])
            if p.statuses:
                bits.append("статусы " + ", ".join(p.statuses))
            if p.payee:
                bits.append("получатель указан")
            if p.document:
                bits.append(f"документ № {p.document}")
            if p.latest:
                bits.append("последний")
            if p.conditions:
                bits.append("условия: " + "; ".join(p.conditions))
            items.append(" ".join(bits))
        flags = f"; признаки: {', '.join(sorted(self.flags))}" if self.flags else ""
        return f"{self.kind}, язык {self.language}{flags}; части: " + (" | ".join(items) or "нет")


# --- ответ модели: форма -------------------------------------------------------------------------------------------
class RawPeriod(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    date_from: str | None = None
    date_to: str | None = None
    said: str = ""


class RawPart(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ask: str = "other"
    text: str = ""
    date_from: str | None = None
    date_to: str | None = None
    period_said: str = ""
    period_error: str | None = None
    periods: list[RawPeriod] = []
    accounts: list[str] = []
    each_account: bool = False
    direction: str | None = None
    statuses: list[str] = []
    payee: str | None = None
    payees: list[str] = []
    amount: str | None = None
    document: str | None = None
    latest: bool = False
    conditions: list[str] = []
    premise: str | None = None

    @field_validator("accounts", "statuses", "payees", "conditions", mode="before")
    @classmethod
    def _as_list(cls, value: Any) -> Any:
        if value is None:
            return []
        if isinstance(value, str | int | float):
            return [str(value)]
        return [str(v) for v in value if v is not None]

    @field_validator(
        "amount", "document", "date_from", "date_to", "payee", "direction", "period_error", "premise", mode="before"
    )
    @classmethod
    def _as_text(cls, value: Any) -> Any:
        return None if value is None or value == "" else str(value)

    @field_validator("text", "period_said", mode="before")
    @classmethod
    def _as_said(cls, value: Any) -> Any:
        return "" if value is None else str(value)

    @field_validator("each_account", "latest", mode="before")
    @classmethod
    def _as_flag(cls, value: Any) -> Any:
        return bool(value) if value is not None else False


class RawUnderstanding(BaseModel):
    model_config = ConfigDict(extra="ignore")

    language: str = "ru"
    kind: str = "question"
    flags: list[str] = []
    parts: list[RawPart] = []

    @field_validator("flags", mode="before")
    @classmethod
    def _as_list(cls, value: Any) -> Any:
        if value is None:
            return []
        return [str(value)] if isinstance(value, str) else [str(v) for v in value]


STATUS_WORDS = {
    "draft": "draft", "черновик": "draft", "ready": "ready", "ready_to_sign": "ready", "signing": "ready", "on_signature": "ready",
    "processing": "processing", "accepted": "processing", "in_progress": "processing", "suspended": "suspended", "held": "suspended",
    "paused": "suspended", "rejected": "rejected", "declined": "rejected", "refused": "rejected", "executed": "executed",
    "done": "executed", "completed": "executed", "success": "executed", "all": "all", "any": "all",
}  # fmt: skip
DIRECTIONS = {
    "out": "out",
    "debit": "out",
    "outgoing": "out",
    "in": "in",
    "credit": "in",
    "incoming": "in",
    "both": "both",
    "all": "both",
}
ACCOUNT_RE = re.compile(r"(\d{4})(?!\d)")
LABEL_RE = re.compile(r"\[(?:КОНТРАГЕНТ|ЛИЦО|КЛИЕНТ)_\d+\]")
# метка, которую модель переписала по-своему: «|КОНТРАГЕНТ_1|,», «КОНТРАГЕНТ_1», «(КОНТРАГЕНТ 1)» (GigaChat, 03.12)
LOOSE_LABEL_RE = re.compile(r"[\[|«\"(]?\s*(КОНТРАГЕНТ|ЛИЦО|КЛИЕНТ|УНП|СЧ[ЁЕ]Т)[_ ](\d+)\s*[\]|»\")]?[,.;:]?", re.IGNORECASE)


def _label(text: str) -> str:
    """Метки — в каноническом виде «[КОНТРАГЕНТ_1]», как их пишет таблица меток."""
    return LOOSE_LABEL_RE.sub(lambda m: f"[{m.group(1).upper().replace('Е', 'Ё') if m.group(1).upper().startswith('СЧ') else m.group(1).upper()}_{m.group(2)}]", text or "")


def _day(text: str | None) -> tuple[date | None, bool]:
    """Дата из ответа модели: ISO или «20.11.2026». Второе — True, если дата названа, но такой нет («2026-11-31»)."""
    if not text:
        return None, False
    raw = text.strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", raw) or None
    if m is not None:
        year, month, day = (int(x) for x in m.groups())
    elif (b := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", raw)) is not None:
        day, month, year = (int(x) for x in b.groups())
    else:
        return None, True
    try:
        return date(year, month, day), False
    except ValueError:
        return None, True


def _period(date_from: str | None, date_to: str | None, said: str) -> tuple[Period | None, str]:
    """Период из двух дат модели. Ошибка — «reversed» (конец раньше начала) или «invalid» (такой даты нет)."""
    start, bad_start = _day(date_from)
    end, bad_end = _day(date_to)
    if bad_start or bad_end:
        return None, "invalid"
    if start is None and end is None:
        return None, ""
    start = start or end
    end = end or start
    if start is None or end is None:
        return None, ""
    if end < start:
        return None, "reversed"
    return Period(start, end, said.strip()[:80]), ""


def _amount(text: str | None) -> Decimal | None:
    if not text:
        return None
    clean = re.sub(r"[^\d.,-]", "", text).replace(",", ".")
    if clean.count(".") > 1:
        head, _, tail = clean.rpartition(".")
        clean = head.replace(".", "") + "." + tail
    try:
        value = Decimal(clean)
    except (InvalidOperation, ValueError):
        return None
    return value.quantize(Decimal("0.01")) if value.is_finite() else None


TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def _brackets(text: str) -> str:
    """Скобки JSON, которые GigaChat путает (03.12: «"periods":[{…},{…},"direction":"out"}]}]}» — список не закрыт перед
    следующим ключом): ключ внутри списка закрывает список, лишние закрывающие скобки убираются, незакрытые — дописываются."""
    out: list[str] = []
    stack: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j, esc = i + 1, False
            while j < n and (esc or text[j] != '"'):
                esc = not esc and text[j] == "\\"
                j += 1
            k = j + 1
            while k < n and text[k] in " \t\r\n":
                k += 1
            if k < n and text[k] == ":" and stack and stack[-1] == "[":
                while out and out[-1] in " \t\r\n":
                    out.pop()
                if out and out[-1] == ",":
                    out.pop()
                out.append("],")
                stack.pop()
            out.append(text[i : j + 1])
            i = j + 1
            continue
        if c in "[{":
            stack.append(c)
            out.append(c)
        elif c in "]}":
            if stack and stack[-1] == ("[" if c == "]" else "{"):
                stack.pop()
                out.append(c)
        else:
            out.append(c)
        i += 1
    out.extend("]" if b == "[" else "}" for b in reversed(stack))
    return "".join(out)


def _loads(text: str) -> Any | None:
    """JSON из ответа модели. GigaChat иногда ставит запятую перед `}` или `]` и вставляет в строки неразрывные
    пробелы и «умные» кавычки вокруг ключей — это чиним; остальное не угадываем: не по форме — None."""
    try:
        return json.loads(text)
    except ValueError:
        pass
    fixed = TRAILING_COMMA_RE.sub(r"\1", text.replace("“", '"').replace("”", '"').replace("\xa0", " "))
    for attempt in (fixed, TRAILING_COMMA_RE.sub(r"\1", _brackets(fixed))):
        try:
            return json.loads(attempt)
        except ValueError:
            continue
    return None


def from_json(data: str | dict[str, Any], *, tails: list[str] | None = None, unmask: Any = None,
              ids: dict[str, str] | None = None, model: str = "", source: str = "model") -> Understanding | None:  # fmt: skip
    """Разбор из ответа модели. `tails` — хвосты счетов клиента (для «второй счёт» модель уже назвала хвост; здесь —
    только проверка формы), `unmask` — метка → название, `ids` — метка → номер контрагента справочника. Не по форме — None."""
    if isinstance(data, str):
        found = re.search(r"\{.*\}", data, re.S)
        if found is None:
            return None
        loaded = _loads(found.group(0))
        if loaded is None:
            return None
        data = loaded
    if not isinstance(data, dict):
        return None
    try:
        raw = RawUnderstanding.model_validate(data)
    except ValidationError:
        return None
    ids = ids or {}
    back = unmask or (lambda s: s)
    parts: list[Part] = []
    for rp in raw.parts[:6]:
        ask = rp.ask.strip().lower()
        ask = ask if ask in ASKS else "other"
        period, error = _period(rp.date_from, rp.date_to, rp.period_said or rp.text)
        if rp.period_error in ("reversed", "invalid"):
            period, error = None, rp.period_error
        periods = []
        for rpp in rp.periods[:3]:
            one, bad = _period(rpp.date_from, rpp.date_to, rpp.said)
            if bad:
                error = error or bad
            elif one is not None:
                periods.append(one)
        if ask == "compare" and period is None and periods:
            period = periods[0]
        if period is not None and periods and (periods[0].start, periods[0].end) != (period.start, period.end):
            periods.insert(0, period)
        accounts: list[str] = []
        for acc in rp.accounts:
            m = ACCOUNT_RE.search(str(acc).zfill(4))
            if m and m.group(1) not in accounts:
                accounts.append(m.group(1))
        direction = DIRECTIONS.get((rp.direction or "").strip().lower())
        statuses = tuple(dict.fromkeys(s for s in (STATUS_WORDS.get(x.strip().lower()) for x in rp.statuses) if s))
        if statuses == ("executed",):
            statuses = ()  # «исполненные», «проведённые», «отклонённые не считай» — это и есть платежи по умолчанию
        label = _label((rp.payee or "").strip()).strip()
        payee = back(label).strip() if label else None
        payee_id = ids.get(label) if label else None
        if payee and re.search(r"КОНТРАГЕНТ|ЛИЦО_|КЛИЕНТ_", payee, re.IGNORECASE):
            payee = None  # метка не узналась — имени нет; служебное слово человеку не показываем
        payees = tuple(x for x in (back(_label(x)).strip() for x in rp.payees if x and x.strip()) if not re.search(r"КОНТРАГЕНТ", x, re.IGNORECASE))
        document = re.sub(r"\D", "", rp.document or "") or None
        parts.append(
            Part(
                ask=ask,
                text=back(_label(rp.text))[:300],
                period=period,
                accounts=tuple(accounts),
                each_account=rp.each_account,
                direction=direction,
                statuses=statuses,
                payee=payee or None,
                payees=payees,
                amount=_amount(rp.amount),
                document=document if document and 5 <= len(document) <= 12 else None,
                conditions=tuple(back(_label(c)).strip()[:80] for c in rp.conditions if c.strip())[:6],
                periods=tuple(periods),
                period_error=error,
                period_said=back(rp.period_said)[:80],
                latest=rp.latest,
                payee_id=payee_id,
                premise=rp.premise if rp.premise in ("one_account", "no_history") else "",
            )  # fmt: skip
        )
    language = raw.language.strip().lower()[:2]
    kind = raw.kind.strip().lower()
    return Understanding(
        language=language if language in ("ru", "be", "en") else "ru",  # type: ignore[arg-type]
        kind=kind if kind in ("question", "instruction", "mixed", "smalltalk", "offtopic") else "question",  # type: ignore[arg-type]
        flags=frozenset(f.strip().lower() for f in raw.flags) & FLAGS,
        parts=tuple(parts),
        source=source,
        model=model,
    )


# --- сверка разбора со словами человека (03.12, прогон на GigaChat) -------------------------------------------------
# Разбор слабой модели код сверяет с самой репликой: где слова человека говорят ясно, а разбор — другое, верят словам.
NO_WRITE_SAID_RE = re.compile(
    r"(?<![а-яё])(?:не\s+(?:создавай|создай|готовь|оформляй|делай|надо|нужно|отправляй|плати)|ничего\s+не|только\s+(?:вопрос|спрашиваю)|"
    r"просто\s+(?:скажи|спрашиваю|посчитай|узнать)|пока\s+(?:только\s+)?спрашиваю|черновик\s+(?:создавать\s+)?не\s+нужен|это\s+(?:только\s+)?вопрос)"
)
HYPO_SAID_RE = re.compile(
    r"(?<![а-яё])(?:хват(?:ит|ает|ило)|могу\s+ли|смогу\s+ли|позволить|останусь|останется|уйду\s+(?:ли\s+)?в\s+минус|"
    r"если\s+(?:я\s+)?(?:заплачу|переведу|оплачу|перечислю|отправлю))"
)
REPEAT_SAID_RE = re.compile(
    r"^\W*(?:пожалуйста\W+)?(?:повтори\w*|продублируй\w*)\s+(?:\S+\s+){0,2}?(?:плат[её]ж\w*|платёжк\w*|платежк\w*|оплат\w*|перевод\w*)"
)
SINCE_MONTH_RE = re.compile(r"(?<![а-яё])(?:с|со|начиная\s+с)\s+(?:начала\s+)?(?:январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*(?![^.?!]*(?:по|до)\s)")


def _to_today(p: Part, today: date) -> Part:
    """Период «с месяца» без конца: если разбор дал ровно этот месяц целиком, конец — сегодня."""
    q = p.period
    if q is None or q.start.day != 1 or q.end >= today or q.start.month != q.end.month or (q.end + timedelta(days=1)).day != 1:
        return p
    return replace(p, period=Period(q.start, today, q.label))


REFINE_RE = re.compile(r"(?<![а-яёa-z])(?:id|ид|номер\w*|подробн\w*|списком|строками|документ\w*)(?![а-яёa-z])")


def repair(u: Understanding, said: str, today: date) -> Understanding | None:
    """Разбор, сверенный со словами человека. None — разбор противоречит реплике там, где код уверен: прежний путь.

    - «могу ли я себе позволить перевод Бете на 600? не создавай документ», «если перевести альфе 18 тыщ — хватит?» —
      разбор «create_payment» или «balance» становится «forecast»: вопрос-расчёт, а не поручение и не остаток;
    - «повтори последний платёж Бете» — разбор «payments» (показать) становится «repeat_payment»: это поручение;
    - «…, покажи ID двух документов» — уточнение соседней части, а не отдельная просьба: часть «other» убирается;
    - «с 15 по 20 ноября» — модель сказала «даты в обратном порядке», а код ошибки в датах не видит: разбору не верим.
    """
    from apps.agent.core import tz_talk

    low = " ".join((said or "").lower().replace("ё", "е").split())
    parts = list(u.parts)
    flags = set(u.flags)
    kind = u.kind
    if any(p.period_error for p in parts) and tz_talk.bad_period(low, today) is None:
        return None
    if HYPO_SAID_RE.search(low) and (NO_WRITE_SAID_RE.search(low) or "?" in said or flags & {"question", "hypothetical", "negation"}):
        turn = ("create_payment", "repeat_payment", "balance")  # «если перевести альфе 18 тыщ — хватит?» — не остаток, а расчёт
        if any(p.ask in turn for p in parts):
            parts = [replace(p, ask="forecast") if p.ask in turn else p for p in parts]
            flags |= {"hypothetical", "question"}
    elif REPEAT_SAID_RE.search(low) and not NO_WRITE_SAID_RE.search(low) and len(parts) == 1 and parts[0].ask in ("payments", "total", "other"):
        parts = [replace(parts[0], ask="repeat_payment")]
        flags -= NO_WRITE_FLAGS | {"change_payee"}
        kind = "instruction"
    if len(parts) > 1:
        kept = [p for p in parts if not (p.ask == "other" and REFINE_RE.search(p.text.lower()))]
        parts = kept or parts
    if SINCE_MONTH_RE.search(low):
        # «есть дубли с сентября?» — с первого числа месяца до сегодня; GigaChat ставил конец того же месяца (03.12)
        parts = [_to_today(p, today) for p in parts]
    return replace(u, parts=tuple(parts), flags=frozenset(flags), kind=kind)


# --- подсказка модели ----------------------------------------------------------------------------------------------
SYSTEM = """Ты — разборщик реплик клиента онлайн-банка для ИП в Беларуси. Ты ничего не отвечаешь клиенту и ничего не делаешь: ты превращаешь реплику в структуру. Ответ — ТОЛЬКО один JSON-объект, без пояснений и без markdown.

Схема:
{"language": "ru" | "be" | "en",
 "kind": "question" | "instruction" | "mixed" | "smalltalk" | "offtopic",
 "flags": [...],
 "parts": [{"ask": "...", "text": "эта часть словами клиента",
            "date_from": "ГГГГ-ММ-ДД" | null, "date_to": "ГГГГ-ММ-ДД" | null, "period_said": "период словами клиента",
            "period_error": "reversed" | "invalid" | null,
            "periods": [{"date_from": "...", "date_to": "...", "said": "..."}],
            "accounts": ["0020"], "each_account": false, "direction": "out" | "in" | "both" | null,
            "statuses": [], "payee": "..." | null, "payees": [], "amount": "1234.50" | null,
            "document": "20095231" | null, "latest": false, "conditions": [], "premise": null}]}

ask — что спрошено:
balance — остаток денег (всего, на счёте, по каждому счёту); requisites — реквизиты своего счёта; statement — выписка по счёту;
payments — найти платежи (список, последний, по получателю, по номеру, с ID); total — сколько заплатили получателю за период;
spending — сколько потратил всего (все списания); income — сколько пришло (поступления); top_payee — кому ушло больше всего;
compare — сравнить два периода; track — где платёж, статус, что на подписи и что в обработке; why_rejected — почему отклонён или приостановлен;
forecast — хватит ли денег, сколько останется; duplicates — нет ли задвоенных (двойных) платежей;
create_payment — подготовить платёж; repeat_payment — повторить платёж; edit_draft — поправить черновик; cancel — отменить, удалить;
sign — подписать, отправить; explain — почему ты так решил, как посчитал; open_screen — открыть раздел; favorites — избранное, шаблоны; other — прочее о банке.

Правила:
1. Каждый отдельный вопрос или поручение — своя часть, по порядку реплики. «Сколько потратил в ноябре, кому ушло больше всего и сколько пришло» — три части: spending, top_payee, income, у каждой свой период.
2. Период — точные даты включительно, от сегодняшней даты. Месяц без года — ближайший прошедший или текущий: при сегодня 2026-12-02 «в ноябре» = 2026-11-01..2026-11-30, «в декабре» = 2026-12-01..2026-12-02. «С 15 по 20 ноября» = 2026-11-15..2026-11-20. «За 11.11» или «14 сентября» — один день (date_from = date_to). «Последние три месяца» — от того же числа три месяца назад до сегодня. «В этом месяце» — с первого числа до сегодня. «За всё время» или период не назван — null.
3. Ошибка в датах: «с 20 по 15 ноября» (конец раньше начала) — period_error "reversed"; несуществующая дата («31 ноября», «30 февраля») — "invalid". Даты не исправляй и не угадывай: date_from и date_to null, period_said — как сказано.
4. compare: periods — оба периода по порядку реплики, date_from/date_to — первый из них.
5. Счета — последние четыре цифры из списка счетов клиента. «Второй счёт» — второй по списку, «первый» — первый. «Только счёт 0020», «счёт с окончанием 0020» — ["0020"]. «По каждому счёту», «раздельно», «на каждом» — each_account true и accounts []. «С обоих счетов», «всего», «по всем счетам» — accounts [].
6. direction: out — траты, списания, платежи, переводы; in — поступления, приход, входящие, «сколько пришло»; both — и то и другое; null — не сказано.
7. statuses — только названные клиентом: draft (черновик), ready (на подписи, ждёт подписи), processing (в обработке, принят банком), suspended (приостановлен), rejected (отклонён, отказан), executed (исполнен, проведён, успешный, «дошли»), all. «Отклонённые не считай» — ["executed"].
8. payee — получатель, как в реплике; метки вида [КОНТРАГЕНТ_3] переписывай как есть, слово целиком. Два кандидата («либо Альфе, либо Бете») — оба в payees и флаг two_candidates, payee null.
9. latest — «последний», «самый свежий», «крайний». document — номер документа (ID), если назван.
10. Контекст: реплика продолжает прошлый ход («а в октябре?», «а Альфе?», «тому же получателю», «теперь только на счёте 0020», «за тот же месяц») — возьми недостающее (что спрошено, получатель, период, счёт) из прошлого хода и из прошлого разбора.
11. conditions — условия и ограничения клиента своими словами: «только аренда, налоги и взносы», «без внутренних переводов». Поручение с условием («подготовь платёж …, только если хватает денег») — часть create_payment с conditions, а не вопрос об остатке.
15. Уточнение того же вопроса — не отдельная часть: «покажи ID», «с номерами документов», «строками», «подробно» относятся к соседней части. «Что на подписи и что в обработке» — одна часть track.
16. «Объясни проще», «повтори другими словами», «что это значит» о прошлом ответе — explain.
17. premise — предпосылка клиента о своих данных, которую код проверит: one_account — «на моём единственном счёте», «на моём единственном банковском счёте»; no_history — «если история пустая», «раз платежей нет». Иначе null.
12. flags: question — это вопрос, а не поручение; negation — «не создавай», «стоп», «передумал», «ничего не делай»; example — текст в кавычках как пример или цитата; hypothetical — «если», «хватит ли», «могу ли», «прикинь»; two_candidates; fix_text — исправить текст; change_payee — «давай всё-таки Альфе».
13. language — язык реплики: ru — русский, be — белорусский, en — английский. Части разбора пиши по смыслу, ask — из списка.
14. kind: question — только вопросы; instruction — поручение; mixed — и то и другое; smalltalk — приветствие, благодарность; offtopic — не о банке и не о деньгах клиента.

Примеры (сегодня 2026-12-02, счета клиента: 1) …0010, 2) …0020):
«Дай реквизиты моего второго счёта» → {"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"requisites","text":"реквизиты второго счёта","accounts":["0020"]}]}
«Сколько я потратил в ноябре с обоих счетов, кому ушло больше всего и сколько пришло?» → {"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"spending","text":"сколько потратил в ноябре с обоих счетов","date_from":"2026-11-01","date_to":"2026-11-30","period_said":"в ноябре","direction":"out"},{"ask":"top_payee","text":"кому ушло больше всего","date_from":"2026-11-01","date_to":"2026-11-30","period_said":"в ноябре","direction":"out"},{"ask":"income","text":"сколько пришло","date_from":"2026-11-01","date_to":"2026-11-30","period_said":"в ноябре","direction":"in"}]}
«Сравни траты в октябре и ноябре» → {"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"compare","text":"сравни траты в октябре и ноябре","date_from":"2026-10-01","date_to":"2026-10-31","periods":[{"date_from":"2026-10-01","date_to":"2026-10-31","said":"в октябре"},{"date_from":"2026-11-01","date_to":"2026-11-30","said":"в ноябре"}],"direction":"out"}]}
«Сформируй выписку по счёту 0020 за ноябрь, только поступления» → {"language":"ru","kind":"instruction","flags":[],"parts":[{"ask":"statement","text":"выписка по счёту 0020 за ноябрь, только поступления","date_from":"2026-11-01","date_to":"2026-11-30","period_said":"за ноябрь","accounts":["0020"],"direction":"in"}]}
прошлый ход «Сколько я заплатил [КОНТРАГЕНТ_2] в ноябре?», реплика «А в октябре?» → {"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"total","text":"а в октябре","date_from":"2026-10-01","date_to":"2026-10-31","period_said":"в октябре","payee":"[КОНТРАГЕНТ_2]","direction":"out"}]}
«Сколько я потратил с 20 по 15 ноября?» → {"language":"ru","kind":"question","flags":["question"],"parts":[{"ask":"spending","text":"сколько потратил с 20 по 15 ноября","period_said":"с 20 по 15 ноября","period_error":"reversed","direction":"out"}]}
«Не создавай платёж, просто скажи, сколько я платил [КОНТРАГЕНТ_1] в ноябре» → {"language":"ru","kind":"question","flags":["question","negation"],"parts":[{"ask":"total","text":"сколько платил в ноябре","date_from":"2026-11-01","date_to":"2026-11-30","period_said":"в ноябре","payee":"[КОНТРАГЕНТ_1]","direction":"out"}]}
«Колькі ў мяне грошай на рахунках?» → {"language":"be","kind":"question","flags":["question"],"parts":[{"ask":"balance","text":"сколько денег на счетах"}]}"""


FAST_MODEL = "claude-haiku-5-5"
TIMEOUT_S = 8.0
# GigaChat: ключ физлица — один поток, разбор может подождать очереди; Lite отвечает JSON за 1–4 с
GIGA_TIMEOUT_S = 12.0
# напоминание в конце реплики: GigaChat после длинной подсказки иногда отвечает словами или оборачивает JSON в ```
GIGA_TAIL = "\n\nОтветь только одним JSON-объектом по схеме из инструкции — без пояснений, без markdown и без ```."
MAX_TOKENS = 1500
MAX_SAID = 2500  # длинное сообщение режется для разбора: хвост важнее приветствия
_FAST: dict[str, Any] = {}  # быстрая модель на файл расхода: клиент API создаётся один раз
_LAST: OrderedDict[str, Understanding] = OrderedDict()  # прошлый разбор разговора: «а в октябре?»
LAST_KEEP = 2000


@dataclass
class Prompt:
    user: str
    labels: Any  # таблица меток этого разбора
    ids: dict[str, str] = field(default_factory=dict)  # метка → номер контрагента справочника
    tails: list[str] = field(default_factory=list)


def enabled(orch: Orchestrator, run: Run) -> bool:
    """Разбор нужен: банк из ТЗ, облачная модель разрешена, у хода есть модель (не встроенные правила)."""
    return (
        (run.ident.bank or "") == "tz"
        and run.direct is None
        and bool(orch.settings.tz_cloud_model)
        and not orch._is_rules(run.provider or orch.provider)
    )


def _chain(provider: Any) -> list[Any]:
    out, seen = [], provider
    for _ in range(8):
        if seen is None:
            break
        out.append(seen)
        seen = seen.__dict__.get("inner") if hasattr(seen, "__dict__") else None
    return out


def giga_of(provider: Any) -> Any | None:
    """GigaChat, если основная модель хода — он (под любыми обёртками: предохранитель, контур). Иначе None."""
    from apps.agent.llm.gigachat import GigaChatProvider

    chain = _chain(provider)
    return chain[-1] if chain and isinstance(chain[-1], GigaChatProvider) else None


def fast_provider(orch: Orchestrator, run: Run) -> Any | None:
    """Быстрая модель разбора через предохранитель расхода основной модели хода: тот же счётчик, те же пределы.
    Основная модель — Claude: разбирает Haiku. Основная — GigaChat: разбирает он же, по той же инструкции (03.12: та
    же подсказка разборщика, что у Claude, — иначе GigaChat получал только недоразобранное кодом, без разбора, без сверки
    маршрута и проверщика с ним). Локальная модель, подставная в тесте — разбора нет."""
    from apps.agent.llm.budget import BudgetGuard, SpendLedger
    from apps.agent.llm.claude import ClaudeProvider
    from apps.agent.llm.factory import spend_file
    from apps.agent.llm.stub import StubProvider

    chain = _chain(run.provider or orch.provider)
    giga = giga_of(run.provider or orch.provider)
    if giga is not None:
        # тот же клиент (токен, очередь к единственному потоку ключа физлица) и тот же счётчик расхода
        guard = next((p for p in chain if isinstance(p, BudgetGuard)), None)
        if guard is None:
            return giga
        return BudgetGuard(
            giga, StubProvider(), guard.ledger, guard.budget_usd, on_event=guard.on_event, total_usd=guard.total_usd
        )
    if not chain or not isinstance(chain[-1], ClaudeProvider):
        return None
    settings = orch.settings
    if settings.claude_api_key is None or not settings.has_claude_key:
        return None
    key = str(spend_file(settings))
    inner = _FAST.get(key)
    if inner is None:
        inner = _FAST[key] = ClaudeProvider(
            settings.claude_api_key, model=FAST_MODEL, effort="low", timeout_s=TIMEOUT_S, max_retries=0
        )
    guard = next((p for p in chain if isinstance(p, BudgetGuard)), None)
    if guard is not None:
        return BudgetGuard(
            inner, StubProvider(), guard.ledger, guard.budget_usd, on_event=guard.on_event, total_usd=guard.total_usd
        )
    return BudgetGuard(
        inner,
        StubProvider(),
        SpendLedger(spend_file(settings)),
        settings.llm_budget_usd,
        total_usd=settings.llm_total_usd,
    )


def remember(run: Run, u: Understanding) -> None:
    _LAST[run.session.id] = u
    _LAST.move_to_end(run.session.id)
    while len(_LAST) > LAST_KEEP:
        _LAST.popitem(last=False)


def last_of(run: Run) -> Understanding | None:
    return _LAST.get(run.session.id)


async def prompt_of(orch: Orchestrator, run: Run) -> Prompt:
    """Что уходит в модель: реплика и прошлый ход с метками вместо имён, УНП и счетов; дата; хвосты счетов клиента."""
    from apps.agent.core import payees, tz_talk
    from apps.agent.privacy.labeler import Labeler
    from apps.common.bank import BankError

    lab = Labeler()  # своя таблица на этот разбор: таблица разговора имён справочника не заучивает (gateway.directory)
    ids: dict[str, str] = {}
    try:
        book = await payees.book(run)
    except BankError:
        book = []
    for cp in book:
        label = lab.register_counterparty(cp.name, cp.unp, cp.iban)
        ids.setdefault(label, cp.id)
    if run.ident.client_name:
        lab.label("client", run.ident.client_name)
    tails = [a.iban[-4:] for a in await tz_talk.accounts_of(run)]
    session_lab = run.session.labeler

    def mask(text: str) -> str:
        return lab.mask_text(session_lab.unmask_text(text or ""))

    lines = [f"Сегодня: {run.clock_today.isoformat()}."]
    lines.append(
        "Счета клиента по порядку: "
        + (", ".join(f"{i}) …{t}" for i, t in enumerate(tails, start=1)) or "счетов нет")
        + "."
    )
    history = run.session.history[-2:]
    said_before = next((m.content for m in reversed(history) if m.role == "user" and m.content), "")
    answered = next((m.content for m in reversed(history) if m.role == "assistant" and m.content), "")
    if said_before:
        answer = re.sub(r"\s+", " ", answered.split("Журнал хода:")[0]).strip()
        lines.append(
            f"Прошлый ход: клиент сказал «{mask(said_before)[:400]}»; помощник ответил: «{mask(answer)[:400]}»."
        )
    prev = last_of(run)
    if prev is not None and said_before:
        lines.append("Прошлый разбор: " + json.dumps(to_json(prev, mask), ensure_ascii=False)[:900])
    said = (run.raw_message or run.message or "").strip()
    if len(said) > MAX_SAID:
        said = said[:600] + " … " + said[-(MAX_SAID - 600) :]
    lines.append(f"Реплика клиента: «{mask(said)}»")
    return Prompt(user="\n".join(lines), labels=lab, ids=ids, tails=tails)


def to_json(u: Understanding, mask: Any = None) -> dict[str, Any]:
    """Разбор обратно в форму ответа модели — для подсказки следующему разбору (имена — метками)."""
    hide = mask or (lambda s: s)
    parts = []
    for p in u.parts:
        item: dict[str, Any] = {"ask": p.ask}
        if p.period is not None:
            item |= {"date_from": p.period.start.isoformat(), "date_to": p.period.end.isoformat()}
        if p.periods[1:]:
            item["periods"] = [{"date_from": x.start.isoformat(), "date_to": x.end.isoformat()} for x in p.periods]
        if p.accounts:
            item["accounts"] = list(p.accounts)
        if p.each_account:
            item["each_account"] = True
        if p.direction:
            item["direction"] = p.direction
        if p.statuses:
            item["statuses"] = list(p.statuses)
        if p.payee:
            item["payee"] = hide(p.payee)
        if p.document:
            item["document"] = p.document
        if p.latest:
            item["latest"] = True
        parts.append(item)
    return {"language": u.language, "kind": u.kind, "parts": parts}


async def parse(orch: Orchestrator, run: Run) -> Understanding | None:
    """Разбор просьбы моделью. None — модели нет, она не ответила или ответила не по форме: всё идёт прежним путём."""
    if not enabled(orch, run) or not (run.raw_message or run.message or "").strip():
        return None
    provider = fast_provider(orch, run)
    if provider is None:
        return None
    try:
        prompt = await prompt_of(orch, run)
    except Exception as exc:  # noqa: BLE001 — разбор необязателен: без него прежний путь
        run.log.emit("verification", "system", tool="understand", status="warning", error_code="PARSE_PROMPT",
                     result_brief=f"разбор просьбы не собран: {type(exc).__name__}")  # fmt: skip
        return None
    giga = giga_of(run.provider or orch.provider) is not None
    user = prompt.user + (GIGA_TAIL if giga else "")
    wait = GIGA_TIMEOUT_S if giga else TIMEOUT_S
    req = LLMRequest(system=SYSTEM, messages=[LLMMessage(role="user", content=user)], max_tokens=MAX_TOKENS,
                     timeout_s=wait, purpose="understand")  # fmt: skip
    started = time.perf_counter()
    try:
        resp = await asyncio.wait_for(provider.complete(req), timeout=wait + 1)
    except (TimeoutError, LLMError, Exception) as exc:  # noqa: BLE001 — сбой разбора не роняет ход
        code = getattr(exc, "code", None) or ("LLM_TIMEOUT" if isinstance(exc, TimeoutError) else "LLM_UNAVAILABLE")
        run.log.emit("llm_call", "agent", tool="understand", status="warning", error_code=str(code), model=getattr(provider, "name", FAST_MODEL),
                     duration_ms=int((time.perf_counter() - started) * 1000),
                     result_brief="разбор просьбы: модель не ответила — прежний путь")  # fmt: skip
        return None
    ms = int((time.perf_counter() - started) * 1000)
    run.llm_calls += 1
    run.log.emit("llm_call", "agent", tool="understand", model=resp.model, duration_ms=ms, tokens_in=resp.usage.input_tokens,
                 tokens_out=resp.usage.output_tokens, cost_usd=str(resp.usage.cost_usd), result_brief="разбор просьбы")  # fmt: skip
    run.llm_log.append({"ts": orch.clock.now().isoformat(), "tokens_in": resp.usage.input_tokens, "tokens_out": resp.usage.output_tokens,
                        "cost_usd": str(resp.usage.cost_usd), "purpose": "understand", "system": SYSTEM, "messages": [{"role": "user", "content": user}],
                        "tools": [], "response": {"text": resp.text, "tool_calls": []}, "model": resp.model})  # fmt: skip
    if str(resp.model).startswith(("stub", "replay")):
        return None  # предохранитель расхода отдал ход правилам: разбора нет
    got = from_json(
        resp.text or "", tails=prompt.tails, unmask=prompt.labels.unmask_text, ids=prompt.ids, model=resp.model
    )
    if got is None:
        run.log.emit("verification", "system", tool="understand", status="warning", error_code="PARSE_FORM",
                     result_brief="разбор просьбы: ответ модели не по форме — прежний путь")  # fmt: skip
        return None
    fixed = repair(got, run.raw_message or run.message or "", run.clock_today)
    if fixed is None:
        run.log.emit("verification", "system", tool="understand", status="warning", error_code="PARSE_CONTRADICTS",
                     result_brief=f"разбор просьбы противоречит словам человека ({got.brief()}) — прежний путь")  # fmt: skip
        return None
    if fixed != got:
        run.log.emit("verification", "system", tool="understand", status="warning", error_code="PARSE_REPAIRED",
                     result_brief=f"разбор сверен со словами человека: было {got.brief()}")  # fmt: skip
    got = fixed
    remember(run, got)
    run.model_name = run.model_name or resp.model
    run.log.emit(
        "verification", "system", tool="understand", duration_ms=ms, result_brief=f"разбор просьбы: {got.brief()}"
    )
    return got


# --- исполнение по разбору -----------------------------------------------------------------------------------------
# что код исполняет сам по разбору: чтения банка из ТЗ. Запись, прогноз, «почему», болтовня — прежний путь
EXEC_ASKS = frozenset(
    {"balance", "requisites", "statement", "payments", "total", "spending", "income", "top_payee", "compare", "track",
     "why_rejected", "duplicates"}
)  # fmt: skip
OPEN_SCREENS = ("requisites", "statement")


def reads_only(u: Understanding | None) -> bool:
    """По разбору в реплике только вопросы: ни одного поручения (платёж, повтор, правка, отмена, подпись) и признак
    «вопрос». Тогда документов этим ходом не готовят — ни маршрут, ни модель."""
    return u is not None and bool(u.parts) and not set(u.asks) & WRITE_ASKS and u.no_write and u.kind != "mixed"


def _call(run: Run, i: int, name: str, **args: Any) -> ToolCall:
    clean = {k: v for k, v in args.items() if v not in (None, "", [], (), False)}
    return ToolCall(id=f"code_{run.turn}" if i == 0 else f"code_{run.turn}_{i}", name=name, arguments=clean)


def _span(p: Part) -> dict[str, str]:
    if p.period is None:
        return {}
    return {"date_from": p.period.start.isoformat(), "date_to": p.period.end.isoformat()}


def _who(p: Part) -> dict[str, str]:
    if p.payee_id:
        return {"counterparty_id": p.payee_id}
    return {"query": p.payee} if p.payee else {}


def _period_line(p: Part) -> str:
    from apps.agent import texts

    said = (p.period_said or p.text or "").strip(" .,?!") or "—"
    return texts.t(f"tz.parse.period_{p.period_error}", said=said)


def _part_calls(run: Run, p: Part, i: int) -> list[ToolCall | str] | None:
    """Одна часть разбора — вызовы операций банка из ТЗ с точными аргументами. None — исполнить нельзя."""
    if p.period_error:
        return [_period_line(p)]
    span, who, accs = _span(p), _who(p), list(p.accounts)
    if p.ask == "balance":
        premise = "one_account" if p.premise == "one_account" else None
        return [_call(run, i, "tz_money", accounts=accs, each_account=p.each_account, premise=premise)]
    if p.ask == "requisites":
        return [_call(run, i + k, "tz_open", screen="requisites", account=acc) for k, acc in enumerate(accs or [None])]
    if p.ask == "statement":
        direction = p.direction if p.direction in ("in", "out") else None
        return [
            _call(run, i, "tz_open", screen="statement", account=accs[0] if accs else None, direction=direction, **span)
        ]
    if p.ask in ("spending", "total") and (who or p.statuses):
        return [_call(run, i, "tz_payments", mode="total", accounts=accs, statuses=list(p.statuses), **who, **span)]
    if p.ask in ("spending", "total"):
        direction = p.direction if p.direction in ("in", "both") else None
        return [_call(run, i, "tz_spending", accounts=accs, each_account=p.each_account, direction=direction, **span)]
    if p.ask == "income":
        return [_call(run, i, "tz_spending", accounts=accs, each_account=p.each_account, direction="in", **span)]
    if p.ask == "top_payee":
        return [_call(run, i, "tz_spending", mode="top", accounts=accs, **span)]
    if p.ask == "compare":
        if len(p.periods) < 2:
            return None
        first, second = p.periods[0], p.periods[1]
        direction = p.direction if p.direction in ("in",) else None
        return [_call(run, i, "tz_spending", mode="compare", accounts=accs, direction=direction, date_from=first.start.isoformat(),
                      date_to=first.end.isoformat(), then_from=second.start.isoformat(), then_to=second.end.isoformat())]  # fmt: skip
    if p.ask == "duplicates":
        return [_call(run, i, "tz_spending", mode="duplicates", accounts=accs, **who, **span)]
    # «документы, которые ждут моей подписи», «что в обработке», «отклонённые»: статусы документов в работе — это
    # судьба документов (track), а не список исполненных платежей (k1b: вместо Беты 720 «на подписи» шли 23 исполненных)
    work = set(p.statuses) & {"draft", "ready", "processing", "suspended", "rejected"}
    if p.ask in ("track", "why_rejected") or (p.ask in ("payments", "total") and work and not p.period):
        if p.document:
            return [_call(run, i, "tz_payments", mode="track", document_id=p.document)]
        return [_call(run, i, "tz_payments", mode="track", **who)]
    if p.ask == "payments":
        if p.document:
            return [_call(run, i, "tz_payments", mode="latest", document_id=p.document)]
        if p.direction == "in" and not who:
            return [_call(run, i, "tz_spending", mode="list", accounts=accs, direction="in", **span)]
        mode = "latest" if p.latest else "list"
        if not who:
            premise = "no_history" if p.premise == "no_history" else None
            return [
                _call(
                    run,
                    i,
                    "tz_payments",
                    mode=mode,
                    everyone=True,
                    accounts=accs,
                    statuses=list(p.statuses),
                    premise=premise,
                    **span,
                )
            ]
        return [_call(run, i, "tz_payments", mode=mode, accounts=accs, statuses=list(p.statuses), **who, **span)]
    return None


def plan(run: Run, u: Understanding | None) -> list[ToolCall | str] | None:
    """Что сделает код по разбору: вызовы операций по частям, по порядку. None — разбор не про чтение или исполнить
    его код не умеет: дальше прежний путь (маршрут, защита записи, модель)."""
    if u is None or not u.parts or len(u.parts) > 4:
        return None
    if u.kind in ("smalltalk", "offtopic") or u.flags & {"example", "fix_text", "two_candidates"}:
        return None
    if any(p.ask not in EXEC_ASKS for p in u.parts):
        return None
    items: list[ToolCall | str] = []
    seen: set[str] = set()
    for k, p in enumerate(u.parts):
        if k and _detail(p):
            continue  # «…, покажи ID документов» — подробность прошлой части, а не новый вопрос
        got = _part_calls(run, p, len(items))
        if got is None:
            return None
        for item in got:
            key = (
                item
                if isinstance(item, str)
                else item.name + json.dumps(item.arguments, sort_keys=True, ensure_ascii=False)
            )
            if key not in seen:  # «что на подписи и что в обработке» — один и тот же список, не два
                seen.add(key)
                items.append(item)
    return items


def _detail(p: Part) -> bool:
    """Часть без своего предмета: «покажи ID», «строками», «с номерами» — уточнение предыдущей части."""
    return p.ask == "payments" and not (
        p.payee or p.document or p.period or p.direction or p.accounts or p.latest or p.period_error
    )


def _mode(call: ToolCall) -> str:
    a = call.arguments
    if call.name == "tz_open":
        return str(a.get("screen") or "")
    if call.name == "tz_payments":
        return str(a.get("mode") or "list") + ("+everyone" if a.get("everyone") else "")
    if call.name == "tz_spending":
        return str(a.get("mode") or "total") + "+" + str(a.get("direction") or "out")
    if call.name == "tz_money":
        return "+".join(sorted(a.get("accounts") or []))
    return ""


def _dates(call: ToolCall, today: date) -> tuple[date, date] | None:
    from apps.agent.tools.periods import resolve_period

    a = call.arguments
    start, end = a.get("date_from"), a.get("date_to")
    if start or end:
        first, _ = _day(str(start or end))
        last, _ = _day(str(end or start))
        return (first, last) if first and last else None
    words = str(a.get("period") or "").strip()
    if call.name == "tz_open" and a.get("screen") == "statement" and not words:
        words = "в этом месяце"  # выписка без периода — за этот месяц (tz_open)
    if not words:
        return None
    found = resolve_period(words, today)
    return (found.date_from, found.date_to) if found.explicit else None


async def _tails(run: Run, call: ToolCall) -> frozenset[str]:
    from apps.agent.core import tz_talk

    a = call.arguments
    out = {str(x)[-4:] for x in (a.get("accounts") or [])}
    if a.get("account"):
        out.add(str(a["account"])[-4:])
    if a.get("account_id"):
        own = await tz_talk.accounts_of(run)
        out |= {acc.iban[-4:] for acc in own if acc.id == a["account_id"]} or {str(a["account_id"])}
    return frozenset(out)


async def _payee_key(run: Run, call: ToolCall) -> str:
    from apps.agent.core import payees
    from apps.common.bank import BankError

    a = call.arguments
    if a.get("counterparty_id"):
        return str(a["counterparty_id"]).split("~", 1)[0]
    said = str(a.get("query") or "").strip()
    if not said:
        return ""
    try:
        book = await payees.book(run)
    except BankError:
        book = []
    from apps.agent.core import tz_talk

    found = payees.distinct(payees.mentions(said, book))
    if len(found) != 1:
        # «гамме», «Гамма», «ООО Гамма» — один контрагент: сравниваем по словам названия с допуском окончаний
        words = [w for w in re.findall(r"[а-яёa-z-]{3,}", said.lower()) if w not in ("ооо", "оао", "зао", "одо", "чуп")]
        found = [cp for cp in book if words and all(tz_talk.like(w, [cp]) for w in words)]
    if len(found) == 1:
        return str(found[0].id).split("~", 1)[0]
    return said.lower().replace("ё", "е")


async def same(run: Run, route: ToolCall, mine: ToolCall) -> bool:
    """Маршрут кода понял то же, что разбор: та же операция и режим, тот же период, счёт, направление, получатель,
    документ и статусы."""
    if route.name != mine.name or _mode(route) != _mode(mine):
        return False
    x, y = route.arguments, mine.arguments
    if str(x.get("document_id") or "") != str(y.get("document_id") or ""):
        return False
    if sorted(x.get("statuses") or []) != sorted(y.get("statuses") or []):
        return False
    if (x.get("direction") or "") != (y.get("direction") or "") and route.name != "tz_spending":
        return False
    if _dates(route, run.clock_today) != _dates(mine, run.clock_today):
        return False
    if await _tails(run, route) != await _tails(run, mine):
        return False
    if bool(x.get("everyone")) != bool(y.get("everyone")) or (x.get("premise") or "") != (y.get("premise") or ""):
        return False
    return await _payee_key(run, route) == await _payee_key(run, mine)


async def execute(orch: Orchestrator, run: Run, items: list[ToolCall | str]) -> None:
    """Части по порядку: каждая — вызов операции тем же путём, что и у модели (реестр, шаги, факты, журнал); ответ —
    строки каждой части по порядку реплики. Вопрос или ошибка в части — на этом остановиться, сделанное не теряется."""
    from apps.agent.core.orchestrator import StepLimit
    from apps.agent.explain.errors import explain_agent_error
    from apps.common.agent_response import AgentErrorCode, RequestState

    await orch._state(run, RequestState.PLANNING)
    blocks: list[list[str]] = []
    ops: list[str] = []
    for item in items:
        if isinstance(item, str):
            blocks.append([item])
            ops.append("understand")
            continue
        run.summary_blocks, run.summary_block_ops, run.summary_lines = [], [], []
        try:
            await orch._execute(run, [item])
        except StepLimit:
            run.error = explain_agent_error(
                AgentErrorCode.STEP_LIMIT.value, {"max_steps": str(orch.settings.max_steps)}
            )
            break
        lines = [line for block in run.summary_blocks for line in block]
        if run.clarification is not None:
            done = [line for block in blocks for line in block]
            if done:
                run.clarification.question = "\n".join([*done, run.clarification.question])
            break
        if run.error is not None or run.refusal is not None:
            break
        if lines:
            blocks.append(lines)
            ops.append(item.name)
    run.summary_blocks, run.summary_block_ops = blocks, ops
    run.summary_lines = [line for block in blocks for line in block]
    run.summary_key = run.summary_key or "answer"
    run.keep_template, run.code_only = True, True
    run.keep_lines = max(run.keep_lines, len(run.summary_lines))
