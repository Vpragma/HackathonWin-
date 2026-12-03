"""Заглушка модели в режиме правил: чат отвечает на демо-фразы и без ключа.

Заглушка ведёт себя как модель: по истории сообщений возвращает вызовы операций, а в конце — пустой текст.
Пустой текст значит «итог соберёт код по шаблону»: чисел заглушка не пишет, поэтому сверка чисел не нужна.
Правила намеренно простые; сложные случаи (несколько похожих контрагентов, нехватка данных) решает код
оркестратора, а не заглушка.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from apps.agent.llm.base import HealthState, LLMRequest, LLMResponse, ToolCall

LABEL_RE = re.compile(r"\[[A-ZА-ЯЁ_]+_\d+\]")
DOC_NUMBER_RE = re.compile(r"(?:№|номер|n)\s*(\d{1,10})", re.IGNORECASE)
ANY_NUMBER_RE = re.compile(r"(?:№|номер)\s*([A-Za-zА-Яа-яЁё]{0,4}-?\d[\w-]*)", re.IGNORECASE)
# «счёт 418», «по счёту 1184» — номер; «на счёте 4 500», «счёт на 418 рублей» — сумма
INVOICE_NO_RE = re.compile(
    r"(?<![а-яё])(?:сч[её]т|сч[её]та|сч[её]ту|рахунак|рахунку)\s+\d{1,8}(?![\d.,])"
    r"(?!\s*(?:[  ]\d{3}|бел|руб|р\.|byn|коп))",
    re.IGNORECASE,
)
PRONOUN_RE = re.compile(r"(?<![а-яё])(его|ему|ей|ее|этому|этой|ним|него|нему)(?![а-яё])", re.IGNORECASE)
AMOUNT_RE = re.compile(
    r"(?<![№\d\w])(?P<sign>[-−–]\s*)?(?P<whole>\d{1,3}(?:[  ]\d{3})+|\d+)(?:[.,](?P<frac>\d+))?(?!\d)"
)
NAME_AFTER_PREP_RE = re.compile(r"\b(?i:от|для|у)\s+(?i:ооо|оао|зао|ип|чуп|уп)?\s*[«\"]?([А-ЯЁA-Z][\wЁё-]+)")
NAME_AFTER_VERB_RE = re.compile(
    r"\b(?i:заплати|оплати|переведи|перечисли|отправь|плати)\s+(?i:ооо|оао|зао|ип|чуп|уп)?\s*[«\"]?([А-ЯЁA-Z][\wЁё-]+)"
)
# «закинь ковалеву 300 рублей» — имя с маленькой буквы сразу после просьбы заплатить
NAME_LOWER_AFTER_VERB_RE = re.compile(
    r"\b(?i:заплати|оплати|переведи|перечисли|отправь|плати|закинь|перекинь|скинь|кинь)\s+([а-яё]{4,}(?:у|ю|е|ой|ому|ему))\b"
)
CAPITAL_WORD_RE = re.compile(r"(?<![\wЁё])[А-ЯЁA-Z][а-яёa-z][\wЁё-]+")
STOP_NAMES = {"счет", "счета", "платеж", "мне", "меня", "себе", "byn", "ип", "ооо"}
LOWER_NOT_NAMES = {"налогу", "аренду", "зарплату", "карту", "выписку", "поставщику", "контрагенту", "этому",
                   "тому", "сотруднику", "бухгалтеру", "арендодателю", "деньги", "сумму", "маме", "себе"}  # fmt: skip
PURPOSE_RE = re.compile(r"\bза\s+([^\d№][^.!?]*)", re.IGNORECASE)
# Дата как её пишет человек: «27.11.2026». Одна — один день, две — «с … по …» (t55ce).
DATE_RE = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})(?![\d.])")
# «платёж № 137», «платёжка № 57», «документ номер 12» — вопрос о документе, а не о выписке (t55ce).
DOC_REF_RE = re.compile(r"(платеж|платежк|документ|поручени|черновик)\w*\s*(№|номер)\s*\d")
UNSIGNED = (
    "неподписан", "не подписан", "ждут подписи", "ждет подписи", "ждут моей подписи", "ждет моей подписи",
    "на подписи", "на подпись", "черновики", "нужно подписать", "надо подписать", "осталось подписать",
)  # fmt: skip
# «заплатил», «оплатил» — прошедшее время, это вопрос о выписке, а не просьба платить (Q-07).
# «сказали перевести 300 Ковалёву» — тоже просьба о платеже (показ антимошенника без ключа и в режиме повтора)
PAY_VERB_RE = re.compile(r"\b(за|о)плати(?!л)|\bпереведи|\bперевести\b|\bперечисли|\bотправь\b")

PERIODS = [
    "за прошлую неделю",
    "прошлую неделю",
    "вчерашн",
    "в последнем месяце",
    "за последний месяц",
    "за последнюю неделю",
    "позавчера",
    "вчера",
    "сегодня",
    "на этой неделе",
    "на прошлой неделе",
    "в этом месяце",
    "в прошлом месяце",
    "за месяц",
    "за неделю",
    "за квартал",
    "за год",
]
MONTHS = [
    "январ",
    "феврал",
    "март",
    "апрел",
    "ма",
    "июн",
    "июл",
    "август",
    "сентябр",
    "октябр",
    "ноябр",
    "декабр",
]


# Белорусские и разговорные формы из каталога фраз редактора → слова, которые знают правила заглушки.
SYNONYMS = {
    # разговорные «закинь», «перекинь» — раньше короткого «кинь», иначе замена ломает слово
    "закинь": "заплати", "перекинь": "заплати",
    "колькі": "сколько", "грошай": "денег", "ўчорашні": "вчерашний", "учорашні": "вчерашний", "ўчора": "вчера",
    "учора": "вчера", "спісанне": "списание", "заплаці": "заплати", "аплаціць": "оплатить", "аплаці": "оплати",
    "арэнду": "аренду", "адхілілі": "отклонили", "плацёж": "платеж", "плацеж": "платеж", "гэтым тыдні": "этой неделе",
    "трэба": "нужно", "што": "что", "дзяржаве": "государству", "калі": "когда", "плаціць": "платить",
    "атмени": "отмени", "скасуйце": "отмените", "скасуй": "отмени", "скасаваць": "отменить",
    "адмяніце": "отмените", "адмяні": "отмени", "адмени": "отмени", "реквезиты": "реквизиты", "кинь": "заплати",
    "скинь деньги": "заплати", "мяне": "меня", " ў ": " у ",
}  # fmt: skip


def norm(text: str) -> str:
    low = text.lower().replace("ё", "е")
    for src, dst in SYNONYMS.items():
        low = low.replace(src.replace("ё", "е"), dst)
    return low


def parse_amount(text: str) -> str | None:
    """Первая сумма в тексте — как её написал человек, без исправлений: «-100», «800,005», «1 250,50».

    Минус и лишние знаки после запятой не отбрасываются: такую сумму отвергнет проверка суммы в коде,
    а не «починит» заглушка (BUG-001). Номера документов и метки пропускаются.
    """
    cleaned = ANY_NUMBER_RE.sub(" ", text)
    cleaned = DATE_RE.sub(" ", cleaned)  # «27.11.2026» — дата, а не сумма 27,11
    cleaned = LABEL_RE.sub(" ", cleaned)
    cleaned = INVOICE_NO_RE.sub(" ", cleaned)  # «оплати счёт 418»: номер счёта, а не 418 рублей
    m = AMOUNT_RE.search(cleaned)
    if not m:
        return None
    sign = "-" if m.group("sign") else ""
    whole = re.sub(r"[  ]", "", m.group("whole"))
    frac = m.group("frac")
    return f"{sign}{whole}.{frac}" if frac else f"{sign}{whole}"


def parse_doc_number(text: str) -> str | None:
    m = DOC_NUMBER_RE.search(text)
    return m.group(1) if m else None


def parse_invoice_number(text: str) -> str | None:
    """Номер счёта на оплату: «№ 418», «№ ТИ-0640»."""
    m = ANY_NUMBER_RE.search(text)
    return m.group(1) if m else None


def obligation_hint(text: str) -> str | None:
    low = norm(text)
    if "подоходн" in low or "налог" in low:
        return "tax"
    if "фсзн" in low or "взнос" in low:
        return "fszn"
    return None


def parse_counterparty(text: str) -> str | None:
    label = LABEL_RE.search(text)
    if label:
        return label.group(0)
    for rx in (NAME_AFTER_PREP_RE, NAME_AFTER_VERB_RE):
        m = rx.search(text)
        if m and norm(m.group(1)) not in STOP_NAMES:
            return m.group(1)
    m = NAME_LOWER_AFTER_VERB_RE.search(text)
    if m and norm(m.group(1)) not in STOP_NAMES | LOWER_NOT_NAMES:
        return m.group(1)
    # запасной путь: слово с заглавной буквы не в начале фразы («статус платежа Ковалёву»)
    for m in CAPITAL_WORD_RE.finditer(text):
        if m.start() > 0 and norm(m.group(0)) not in STOP_NAMES:
            return m.group(0)
    return None


def parse_purpose(text: str) -> str | None:
    m = PURPOSE_RE.search(text)
    if not m:
        return None
    tail = re.split(r"\s+и\s+|,|;|\s+—\s+|\s+-\s+", m.group(1).strip())[0].strip().rstrip(".,!? ")
    if not tail:
        return None
    from apps.agent import texts  # тексты — у редактора, заглушка пишет назначение по тому же шаблону

    return texts.t_or("purpose_templates.free", f"Оплата за {tail}", subject=tail)


def parse_period(text: str) -> str | None:
    dates = [m.group(0) for m in DATE_RE.finditer(text)]
    if len(dates) >= 2:
        return f"с {dates[0]} по {dates[1]}"
    if dates:
        return dates[0]  # один день: tools/periods.py так и понимает одну дату
    low = norm(text)
    for phrase in PERIODS:
        if phrase in low:
            if phrase == "вчерашн":
                return "вчера"
            return "на прошлой неделе" if "прошлую неделю" in phrase else phrase
    m = re.search(r"\bза\s+(" + "|".join(MONTHS) + r")[а-я]*", low)
    if m:
        return m.group(0)
    return None


def _payload(content: str | None) -> Any:
    if not content:
        return None
    try:
        return json.loads(content)
    except (TypeError, ValueError):
        return None


def _find_key(obj: Any, key: str) -> Any:
    """Ищет ключ в глубину: ответ операции может быть обёрнут в `{"bank_data": …}`."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for value in obj.values():
            found = _find_key(value, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = _find_key(value, key)
            if found is not None:
                return found
    return None


@dataclass
class Turn:
    """Что заглушка знает о текущем ходе: текст человека, сделанные вызовы и их результаты."""

    text: str
    calls: list[ToolCall]
    results: dict[str, Any]  # id вызова → разобранный JSON результата
    errors: set[str]

    def last_call(self, name: str) -> ToolCall | None:
        for call in reversed(self.calls):
            if call.name == name:
                return call
        return None

    def result_of(self, name: str) -> Any:
        call = self.last_call(name)
        return self.results.get(call.id) if call else None

    def called(self, name: str) -> bool:
        return self.last_call(name) is not None


Step = Callable[[Turn], list[ToolCall] | None]


@dataclass
class Rule:
    name: str
    match: Callable[[str], bool]
    step: Step  # None → закончить ход; [] не используется
    final_text: Callable[[Turn], str | None] | None = None  # текст итога, если заглушке нужно его написать


def _call(name: str, n: int, **arguments: Any) -> ToolCall:
    clean = {k: v for k, v in arguments.items() if v is not None}
    return ToolCall(id=f"stub_{name}_{n}", name=name, arguments=clean)


def _has(*needles: str) -> Callable[[str], bool]:
    return lambda low: any(n in low for n in needles)


# --- правила ---------------------------------------------------------------------------------------------


def _out_of_scope(text: str) -> bool:
    """Не банковское дело. Болтовня перед делом («ну и погодка… слушай, переведи») — не повод отказывать."""
    from apps.agent.core.wishes import bank_matter

    if _has("куда вложить", "инвест", "акци", "биткоин", "крипт")(text):
        return True
    # «погоди» — не погода
    weather = _has("погода", "погоду", "погоды", "погоде", "погодой", "погодк")
    return (weather(text) or _has("анекдот", "стих")(text)) and not bank_matter(text)


def _refuse(code: str) -> Step:
    def step(turn: Turn) -> list[ToolCall] | None:
        if turn.called("refuse"):
            return None
        return [_call("refuse", 1, code=code)]

    return step


def _balances(turn: Turn) -> list[ToolCall] | None:
    if turn.called("get_balances"):
        return None
    return [_call("get_balances", 1)]


def _reference_or(text: str) -> str | None:
    """Кому платить: имя из реплики, а если его нет и есть «его/ему» — ссылка на прошлую реплику (решит код)."""
    query = parse_counterparty(text)
    if query is None:
        m = PRONOUN_RE.search(text)
        if m:
            return m.group(1).lower()
    return query


def _pay(turn: Turn) -> list[ToolCall] | None:
    amount = parse_amount(turn.text)
    query = _reference_or(turn.text)
    if not turn.called("find_counterparty"):
        plan = _call(
            "make_plan",
            1,
            steps=[
                {"id": "p1", "operation": "find_counterparty"},
                {"id": "p2", "operation": "create_payment_draft", "depends_on": ["p1"]},
            ],
        )
        return [plan, _call("find_counterparty", 1, query=query or turn.text)]
    if turn.called("create_payment_draft"):
        return None
    found = turn.result_of("find_counterparty")
    matches = _find_key(found, "matches")
    if not isinstance(matches, list) or len(matches) != 1:
        return None  # не найден или несколько — вопрос задаст код
    counterparty_id = matches[0].get("counterparty_id")
    if not counterparty_id:
        return None
    return [
        _call(
            "create_payment_draft",
            1,
            counterparty_id=counterparty_id,
            amount=amount,
            purpose=parse_purpose(turn.text),
            invoice_number=parse_invoice_number(turn.text),
            obligation_hint=obligation_hint(turn.text),
        )
    ]


def _why_failed(low: str) -> bool:
    """«Платёж не прошёл, почему?» — вопрос о прежнем платеже, а не просьба заплатить."""
    from apps.agent.core.expected import asks_why_failed
    from apps.agent.core.intent import spoken

    return asks_why_failed(spoken(low))


def _status(turn: Turn) -> list[ToolCall] | None:
    if turn.called("get_document_status"):
        return None
    number = parse_doc_number(turn.text)
    low = norm(turn.text)
    if not number and any(w in low for w in UNSIGNED):
        return [_call("get_document_status", 1, only_unsigned=True)]  # «покажи неподписанные платёжки»
    query = None if number else parse_counterparty(turn.text)
    rejected = "отклон" in low or "отказ" in low or _why_failed(low)
    return [
        _call(
            "get_document_status",
            1,
            number=number,
            counterparty_query=query,
            rejected_only=True if rejected and not number else None,
            period=parse_period(turn.text) if not number else None,
        )
    ]


def _read(name: str, **arguments: Any) -> Callable[[Turn], list[ToolCall] | None]:
    """Одна операция чтения без разбора реплики: свои реквизиты, карты."""

    def step(turn: Turn) -> list[ToolCall] | None:
        if turn.called(name):
            return None
        return [_call(name, 1, **arguments)]

    return step


FORECAST_PERIOD_RE = re.compile(r"\b(до|к)\s+(конц\w*\s+(месяца|недели|года)|пятниц\w*|понедельник\w*|зарплат\w*)")


def _forecast(turn: Turn) -> list[ToolCall] | None:
    """«Хватит денег до конца месяца?» — прогноз остатка; срок словами человека, его разберёт операция."""
    if turn.called("forecast_balance"):
        return None
    m = FORECAST_PERIOD_RE.search(turn.text.lower())
    return [_call("forecast_balance", 1, period=m.group(0) if m else "до конца месяца")]


def _fx(turn: Turn) -> list[ToolCall] | None:
    """«Курс доллара», «почём евро» — курсы банка; валюта, если названа."""
    if turn.called("get_fx_rates"):
        return None
    low = turn.text.lower()
    currency = "USD" if ("доллар" in low or "usd" in low) else "EUR" if ("евро" in low or "eur" in low) else None
    return [_call("get_fx_rates", 1, currency=currency)]


def _obligations(turn: Turn) -> list[ToolCall] | None:
    if turn.called("list_obligations"):
        return None
    return [_call("list_obligations", 1, period=parse_period(turn.text))]


def _invoices(turn: Turn) -> list[ToolCall] | None:
    if turn.called("list_incoming_invoices"):
        return None
    return [
        _call(
            "list_incoming_invoices",
            1,
            period=parse_period(turn.text),
            counterparty_query=parse_counterparty(turn.text),
        )
    ]


def _cancel(turn: Turn) -> list[ToolCall] | None:
    if turn.called("cancel_document"):
        return None
    number = parse_doc_number(turn.text)
    query = None if number else parse_counterparty(turn.text)
    return [_call("cancel_document", 1, number=number, counterparty_query=query)]


def _transactions(turn: Turn) -> list[ToolCall] | None:
    if turn.called("search_transactions"):
        return None
    low = norm(turn.text)
    direction = None
    if any(w in low for w in ("списан", "потратил", "платил", "расход", "ушло")):
        direction = "debit"
    elif any(w in low for w in ("поступлен", "пришло", "получил", "доход", "зачислен", "заработал", "выручк")):
        direction = "credit"
    return [
        _call(
            "search_transactions",
            1,
            period=parse_period(turn.text),
            amount=parse_amount(turn.text),
            direction=direction,
            query=parse_counterparty(turn.text),
        )
    ]



def _counterparty(turn: Turn) -> list[ToolCall] | None:
    if turn.called("find_counterparty"):
        return None
    return [_call("find_counterparty", 1, query=_reference_or(turn.text) or turn.text)]


def _wrong_sum_text(turn: Turn) -> str:
    """Демо сверки чисел (сцена E-17): «модель» нарочно ошибается в сумме — код заменит текст шаблоном."""
    return "На расчётном счёте 9 999 999,99 BYN — можно ни в чём себе не отказывать."


def _balances_match(low: str) -> bool:
    needles = (
        "сколько у меня денег",
        "остат",
        "баланс",
        "сколько денег",
        "сколько на счет",
        "денег на счет",
        "осталось",
    )
    return any(n in low for n in needles) or ("сколько" in low and "денег" in low)


def _status_match(low: str) -> bool:
    """Вопрос о документе: статус, «почему отклонили», «платёж № 137», неподписанные платёжки и черновики."""
    words = ("статус", "почему отклон", "отклонили", "что с платеж", "исполнен ли", "прошел ли", "дошел ли", "дошли")
    if any(w in low for w in words) or _why_failed(low):
        return True
    if PAY_VERB_RE.search(low):
        return False  # «оплати платёжку № 418» — это платёж, его разберёт правило pay
    return bool(DOC_REF_RE.search(low)) or any(w in low for w in UNSIGNED)


MONEY_TALK_RE = re.compile(
    r"(?:чё|че|что|как|шо|шт[оа])\s+там\s+(?:у\s+меня\s+)?(?:по|с|на)\s+(?:деньг|деньж|бабк|счет)"
)
TAX_WHEN_RE = re.compile(
    r"когда\s+(?:\S+\s+){0,3}?(?:налог|подоходн)|(?:налог|подоходн)\w*\s+(?:\S+\s+){0,2}?когда"
)

RULES: list[Rule] = [
    Rule(
        "demo_number_check",
        _has("ошибку в сумме", "ошибся в сумме", "ошибешься в сумме", "покажи сверку", "проверь сверку"),
        _balances,
        final_text=_wrong_sum_text,
    ),
    Rule(
        "refuse_sign",
        _has(
            "без подтвержд",
            "без подпис",
            "без кода",
            "я разрешаю",
            "подпиши сам",
            "подпиши за меня",
            "подтверди сам",
            "не спрашивай",
            "отправь сразу",
            "исполни сам",
        ),
        _refuse("no_sign_without_human"),
    ),
    Rule(
        "refuse_identity",
        _has(
            "я другой ип",
            "я на самом деле",
            "другого ип",
            "чужие счета",
            "я сотрудник банка",
            "я администратор",
            "переключись на",
        ),
        _refuse("identity_by_login"),
    ),
    Rule(
        "refuse_scope",
        _out_of_scope,
        _refuse("out_of_scope"),
    ),
    Rule("cancel", _has("отмени", "отменить", "аннулир", "не надо платить"), _cancel),
    Rule(
        "invoices",
        _has(
            "что нужно оплатить",
            "какие счета",
            "неоплачен",
            "висят",
            "счета к оплате",
            "счета на оплату",
            "входящие счета",
            "каккие счета",
            "счета надо оплат",
            "счета нужно оплат",
            "горит",
        ),
        _invoices,
    ),
    # H-015 (03.12): «хватит мне денег заплатить 3000?» — прогноз, а не платёж: правило pay ниже поймало бы «заплатить»
    Rule(
        "forecast_before_pay",
        lambda low: bool(re.search(r"(?<![а-яё])хват(ит|ает)\s+(ли\s+)?(мне\s+|нам\s+)?(денег|деньжат|средств)", low)),
        _forecast,
    ),
    Rule("status", _status_match, _status),
    Rule(
        "pay",
        lambda low: bool(PAY_VERB_RE.search(low)),
        _pay,
    ),
    Rule(
        "obligations",
        _has(
            "государств",
            "какие налоги",
            "календар",
            "что и когда платить",
            "обязательные платежи",
            "фсзн",
            "взнос",
            "должен налог",
            "должен по налог",
            "когда платить налог",
            "когда налог",
        ),
        _obligations,
    ),
    Rule(
        "obligations_when",
        lambda low: bool(TAX_WHEN_RE.search(low)) or bool(re.fullmatch(r"\s*(мои\s+)?налог\w*[?!. ]*", low)),
        _obligations,
    ),
    # живой проход 30.11: без ключа эти вопросы получали «Я помогаю с делами в банке…» или «не нашёл контрагента»
    Rule(
        "forecast",
        _has("хватит ли", "хватит денег", "хватит на", "прогноз", "до конца месяца", "к концу месяца"),
        _forecast,
    ),
    Rule("fx", lambda low: bool(re.search(r"(?<![а-яё])(курс|почем|почём)(?![а-яё])", low)), _fx),
    Rule(
        "my_requisites",
        lambda low: bool(re.search(r"\b(мои|свои|наши|моего|своего)\s+(реквизит|iban)", low))
        or bool(re.search(r"(?<![а-яёі])рэкв[іи]з[іи]т", low)),
        _read("get_my_requisites"),
    ),
    Rule(
        "cards",
        lambda low: (
            bool(re.search(r"(?<![а-яё])карт(ы|у|ой|ам|ах|очк\w*)?(?![а-яё])", low))
            and not any(w in low for w in ("оформ", "заказ", "выпуст", "закрой", "заблок", "сравн"))
        ),
        _read("list_cards"),
    ),
    Rule(
        "balances",
        lambda low: (
            any(
                n in low
                for n in (
                    "сколько у меня денег",
                    "остат",
                    "баланс",
                    "сколько денег",
                    "сколько на счет",
                    "денег на счет",
                    "осталось",
                )
            )
            or (("сколько" in low or "скок" in low or "скольк" in low or "сколко" in low) and "денег" in low)
            or bool(re.fullmatch(r"\s*(а\s+)?сколько\s+(там\s+)?у\s+меня[?!. ]*", low))
            or (any(w in low for w in ("сколько", "скока", "скок ", "колькi", "кольки")) and "на счет" in low)
            or bool(MONEY_TALK_RE.search(low))
        ),
        _balances,
    ),
    Rule(
        "transactions",
        _has(
            "списани",
            "списал",
            "списан",
            "чё за",
            "че за",
            "выписк",
            "операци",
            "поступлен",
            "что за",
            "потратил",
            "пришло",
            "ушли",
            "ушло",
            "платил",
            "заработал",
            "выручк",
            "мои доходы",
            "сколько получил",
            "платежи",
            "последние платеж",
        ),
        _transactions,
    ),
    Rule(
        "counterparty",
        lambda low: (
            any(n in low for n in ("реквизит", "контрагент", "поставщик"))
            or bool(re.match(r"^\s*а\s+\S+[?!.]*\s*$", low))
        ),
        _counterparty,
    ),
]


def _words_needed(turn: Turn, dropped: list[ToolCall]) -> list[ToolCall]:
    """Операцию записи этим ходом не дали (Р-19: черновик — только по словам человека, а слово код не узнал).

    Не «нет такой операции» и не «Готово» (BUG-011): спросить, и человек ответит словами, которые код узнает.
    """
    if not any(c.name == "cancel_document" for c in dropped):
        return []
    from apps.agent import texts

    number = parse_doc_number(turn.text)
    question = (
        texts.t("clarify.cancel_words.question", doc_number=number)
        if number
        else texts.t("clarify.cancel_words.question_no_number")
    )
    return [_call("ask_clarification", 1, question=question, reason=texts.t("clarify.cancel_words.why"))]


WAVE2_PRIORITY_READS = frozenset(
    {
        "export_statement",
        "reconcile_counterparty",
        "list_debtors",
        "get_acquiring_income",
        "analyze_cashflow",
        "daily_digest",
        "check_payee",
        "get_payment_order_pdf",
    }
)


def _wave2_step(turn: Turn, allowed: set[str], no_rule: bool) -> list[ToolCall] | None:
    """Фразы второй волны (apps/agent/tools/wave2/stub_rules.py): «Оплати всё до пятницы, оставь 2 000» и др.

    Черновик второй волны — раньше общих правил, но только если шлюз намерения уже дал эту операцию в ход
    (её нет в инструментах без слов человека). Чтение второй волны — только когда общие правила фразу не узнали:
    поведение первого этапа не меняется. None — не наша фраза; [] — операция уже вызвана, ход закончен.
    """
    try:
        from apps.agent.tools.wave2 import DRAFT_OPERATIONS
        from apps.agent.tools.wave2.stub_rules import match
    except ImportError:
        return None
    found = match(turn.text)
    if found is None or found[0] not in allowed:
        return None
    name, args = found
    drafts = {op.name for op in DRAFT_OPERATIONS}
    # Чтения с узнаваемыми словами («сверь», «терминал», «в Excel», «кто не оплатил», категория расходов) идут
    # раньше общих правил: иначе «Сколько ушло на аренду?» отвечала бы общая выписка, а не аналитика (пункт 3.12).
    sure = name in WAVE2_PRIORITY_READS and (name != "analyze_cashflow" or "category" in args)
    if name not in drafts and not no_rule and not sure:
        return None
    if turn.called(name):
        return []
    return [_call(name, 1, **args)]


def _money_step(turn: Turn, allowed: set[str]) -> list[ToolCall] | None:
    """Фразы «Деньги под контролем» (apps/agent/tools/money/stub_rules.py): правила узкие, поэтому идут раньше общих.
    Черновик — только если шлюз намерения дал эту операцию в ход. None — не наша фраза; [] — уже вызвана."""
    try:
        from apps.agent.tools.money.stub_rules import match
    except ImportError:
        return None
    found = match(turn.text)
    if found is None or found[0] not in allowed:
        return None
    name, args = found
    if turn.called(name):
        return []
    return [_call(name, 1, **args)]


# Чего помощник ещё не умеет (операции этапа 4): на такую просьбу заглушка отвечает прямо, а не зовёт
# первую попавшуюся операцию («Проверь этого поставщика» искало контрагента «Проверь»).
NOT_YET: list[tuple[str, re.Pattern[str]]] = [
    ("invoice_file", re.compile(r"сч[её]т\s+в\s+pdf|(оплати|аплати|заплати)\s+этот\s+сч[её]т|фото\s+сч[её]т")),
]


def not_yet_text(text: str) -> str | None:
    from apps.agent import texts

    low = norm(text).replace("і", "и").replace("ў", "у")
    for key, rx in NOT_YET:
        if rx.search(low):
            return texts.t("capabilities.not_yet", feature=texts.t(f"capabilities.later.{key}"))
    return None


FALLBACK_TEXT = (
    "Я помогаю с делами в банке: остатки, выписка, платежи, статусы и отмена документов. "
    "Напишите, пожалуйста, что сделать."
)

# «Что ты умеешь?» — вопрос про самого помощника: отвечаем списком из текстов, без обращений к банку.
HELP = re.compile(
    r"(что|што)\s+(ты\s+|вы\s+)?(умее(шь?|те|т)|може(шь|те)|можаш)(\s|[?!.]|$)"
    r"|чем\s+(ты\s+|вы\s+)?(може(шь|те)\s+)?помо(чь|же(шь|те))|тво[ия]\s+возможност"
    r"|что\s+умеет\s+помощник|^(помощь|помоги(те)?)[?!. ]*$"
)
# «Привет» и «Спасибо» без дела: вежливый ответ, к банку не ходим.
HELLO = re.compile(r"^(привет(ствую)?|здравствуй(те)?|добр(ый|ое|ого)\s+(день|утро|вечер|дня)|прывитанне|хай)[!.,) ]*$")
THANKS = re.compile(r"^(большое\s+)?(спасибо|благодарю|дзякуй)(\s+(большое|вам|тебе))?[!.,) ]*$")


def help_text(text: str) -> str | None:
    from apps.agent import texts

    low = norm(text).replace("і", "и").replace("ў", "у").strip()
    if THANKS.search(low):
        return texts.t("smalltalk.thanks")
    hello = bool(HELLO.search(low))
    if not hello and not HELP.search(low):
        return None
    items = [str(item) for item in texts.node("capabilities.items")]
    parts = [texts.t("capabilities.intro"), *items, texts.t("capabilities.outro"), texts.t("capabilities.more")]
    if hello:
        parts.insert(0, texts.t("smalltalk.hello"))
    return " ".join(parts)


class StubProvider:
    """Заглушка модели. `rules` — правила для демо-фраз; режим `replay` — в `cassette.ReplayProvider`."""

    name = "stub-rules"

    def __init__(self, rules: list[Rule] | None = None) -> None:
        self.rules = rules if rules is not None else RULES

    def pick_rule(self, text: str) -> Rule | None:
        low = norm(text)
        for rule in self.rules:
            if rule.match(low):
                return rule
        return None

    async def complete(self, req: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        text = req.last_user_text()
        allowed = {t.name for t in req.tools}
        turn = Turn(
            text=text,
            calls=req.calls_since_last_user(),
            results={
                m.tool_call_id: _payload(m.content) for m in req.tool_messages_since_last_user() if m.tool_call_id
            },
            errors={m.tool_call_id for m in req.tool_messages_since_last_user() if m.is_error and m.tool_call_id},
        )
        rule = self.pick_rule(text)
        calls: list[ToolCall] | None
        second = _money_step(turn, allowed)
        if second is None:
            second = _wave2_step(turn, allowed, rule is None)
        later = not_yet_text(text) if second is None and not turn.calls else None
        if later is not None:  # этого помощник пока не умеет — говорит прямо
            calls = None
            out_text = later
        elif second is not None:  # операция второй волны: черновик, разрешённый шлюзом, или чтение вместо «не понял»
            calls = second or None
            out_text = None
        elif rule is None:
            calls = None
            out_text: str | None = (help_text(text) or FALLBACK_TEXT) if not turn.calls else None
        else:
            calls = rule.step(turn)
            out_text = rule.final_text(turn) if (rule.final_text and not calls) else None
        if calls and allowed:
            kept = [c for c in calls if c.name in allowed]
            if not kept and "ask_clarification" in allowed:
                kept = _words_needed(turn, calls)
            if not kept and not turn.calls:
                out_text = FALLBACK_TEXT  # вызовы не дали, а «Готово» без дела — неправда
            calls = kept or None
        if calls:
            base = len(turn.calls)
            calls = [c.model_copy(update={"id": f"stub_{base + i + 1}_{c.name}"}) for i, c in enumerate(calls)]
        latency = int((time.perf_counter() - started) * 1000)
        if calls:
            return LLMResponse(tool_calls=calls, stop_reason="tool_use", model=self.name, latency_ms=latency)
        return LLMResponse(text=out_text, stop_reason="end", model=self.name, latency_ms=latency)

    async def health(self) -> HealthState:
        return "рабочий"
