"""Разбор фраз «Деньги под контролем» без модели: правила в коде для заглушки (docs/10, раздел 5).

`match(text) -> (имя операции, аргументы) | None`. Сумму, слово отбора и вариант графика берём только из слов
человека: чего нет во фразе, того нет в аргументах — операция спросит. Правила узкие: общие фразы первой
и второй волны («покажи выписку за ноябрь», «сколько ушло на аренду») сюда не попадают.
"""

from __future__ import annotations

import re
from typing import Any

from apps.agent.tools.wave2.stub_rules import amounts, norm, period_phrase

LESS_PAYMENT_RE = re.compile(
    r"уменьши(?:ть)?\s+платеж|платеж\s+меньше|меньше\s+платить|снизь\s+платеж|пла[тц]еж\w*\s+(?:\S+\s+){0,3}?менш"
)
# слово → категория расходов; основа слова, чтобы ловить падежи, опечатки и белорусские формы
CATEGORY_STEMS: list[tuple[str, tuple[str, ...]]] = [
    ("groceries", ("продукт", "прадукт", "еду ", "еда ", "магазин", "супермаркет")),
    ("travel", ("поездк", "паездк", "путешеств", "падарожж", "командировк", "авиабилет", "отел", "гостиниц")),
    ("fuel", ("топлив", "палив", "бензин", "заправк", "азс")),
    ("cafe", ("кафе", "ресторан", "рэстаран", "кофе", "обед")),
    ("transport", ("такси", "транспорт")),
    ("telecom", ("связь", "связи", "интернет", "мобильн", "телефон")),
    ("ads", ("реклам", "сервис")),
    ("cash", ("наличн", "снятие")),
]
SPEND_WORDS = ("трачу", "трат", "ушло", "уходит", "потратил", "расход", "выдатк", "пайшло", "плачу")
WORD_MARKERS_RE = re.compile(
    r"(?:где\s+есть|где\s+упомина\w+|со\s+словом|по\s+слову|содерж\w+|с\s+названием|только\s+по|только\s+от|только\s+с"
    r"|дзе\s+ёсць|дзе\s+есть|от\s+компании|от\s+фирмы|по\s+контрагенту)\s+(?:слов\w+\s+)?[«\"“]?"
    r"([^\s,.;:!?»\"”]+(?:\s+[A-Za-z][^\s,.;:!?»\"”]*)?)",
    re.IGNORECASE,
)
LATIN_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9&-]{2,}(?:\s+[A-Z][A-Za-z0-9&-]+)?)\b")
QUOTED_RE = re.compile(r"[«\"“]([^»\"”]{2,40})[»\"”]")
FILE_WORDS = ("pdf", "пдф", "csv", "файл")
NOT_WORDS = {"pdf", "csv", "excel", "xlsx", "byn", "usd", "eur", "iban"}


def _has(low: str, *stems: str) -> bool:
    return any(s in low for s in stems)


def categories(low: str) -> list[str]:
    """Категории расходов в порядке упоминания."""
    found: list[tuple[int, str]] = []
    padded = f" {low} "
    for key, stems in CATEGORY_STEMS:
        positions = [padded.find(s) for s in stems if s in padded]
        if positions:
            found.append((min(positions), key))
    return [key for _, key in sorted(found)]


def filter_word(raw: str) -> str | None:
    """Слово отбора для выписки: в кавычках, после «где есть», или название латиницей."""
    if m := QUOTED_RE.search(raw):
        return m.group(1).strip()
    if m := WORD_MARKERS_RE.search(raw):
        word = m.group(1).strip(' «»"“”')
        if word and word.lower() not in NOT_WORDS:
            return word
    for m in LATIN_RE.finditer(raw):
        if m.group(1).lower() not in NOT_WORDS:
            return m.group(1)
    return None


def _period(raw: str, low: str) -> dict[str, Any]:
    if _has(low, " за ", " с ", "полгода", "месяц", "квартал", "год", "летом", "зимой", "осенью", "весной", " в "):
        return {"period": period_phrase(raw)}
    return {}


def match(text: str) -> tuple[str, dict[str, Any]] | None:
    raw = text or ""
    low = norm(raw)
    if not low:
        return None
    padded = f" {low} "

    # --- кредит: досрочное погашение (черновик) и сведения ---
    credit = _has(low, "кредит", "крэды", "займ")
    early = _has(low, "досрочн", "датэрмин")
    repay = _has(low, "погаси", "погаш", "закрой", "закрыть", "пагас", "пагаш")
    if early or (credit and repay):
        args: dict[str, Any] = {}
        whole = _has(low, "полностью", "целиком", "весь кредит", "цалкам")
        if whole or (_has(low, "закрой", "закрыть") and not amounts(raw)):
            args["mode"] = "full"
        elif LESS_PAYMENT_RE.search(low):
            args["mode"] = "reduce_payment"
        elif _has(low, "сократи срок", "сократить срок", "срок", "быстрее") or re.search(r"(?<!да)тэрмин", low):
            args["mode"] = "reduce_term"  # «датэрмінова» — «досрочно», а не «срок»
        found = amounts(raw)
        if found and args.get("mode") != "full":
            args["amount"] = found[0]
        return "create_loan_repayment", args
    if credit and _has(low, "платеж", "плацеж", "платить", "остал", "график", "долг", "по кредиту", "па крэдыце",
                       "проценты", "есть ли", "какие у меня", "какой у меня", "мой кредит", "мои кредит",
                       "про кредит", "о кредите", "должен банку"):  # fmt: skip
        if not _has(low, "заявк", "оформи", "хочу взять", "доступен", "дадут", "новый кредит", "подай"):
            return "get_loan_info", {}

    # --- карты с возвратом ---
    cashback = _has(low, "кэшбэк", "кешбэк", "кэшбек", "кешбек", "cashback", "кэшбак", "кешбак", "возврат")
    card = _has(low, "карт")
    if card and _has(low, "оформи", "оформить", "закажи", "заказать", "замов", "хочу эту", "хочу карту", "подключи"):
        if not _has(low, "блок", "лимит"):
            args = {}
            if m := QUOTED_RE.search(raw):
                args["product"] = m.group(1).strip()
            return "order_card", args
    if (cashback and (card or _has(low, "выгодн", "подбери"))) or (card and _has(low, "подбери", "выгоднее", "выгадн")):
        args = {}
        if _has(low, "за год", "12 месяц"):
            args["months"] = 12
        elif _has(low, "3 месяц", "три месяц", "квартал"):
            args["months"] = 3
        return "compare_cards", args

    # --- пакет услуг ---
    if _has(low, "пакет") and _has(low, "смени", "сменить", "поменя", "перейди", "перейти", "переведи", "подключи",
                                   "змяни"):  # fmt: skip
        args = {}
        if m := QUOTED_RE.search(raw):
            args["plan"] = m.group(1).strip()
        return "change_tariff_plan", args

    # --- экономия и «больше обычного» ---
    if _has(low, "сэконом", "сэканом", "экономи", "эканом", "зэканом", "переплачива", "пераплачва", "где я теряю",
            "на чем сократить", "сократить расходы", "лишние траты", "лишние расходы"):  # fmt: skip
        return "find_savings", {}
    if _has(low, "чем обычно", "чым звычайна", "обычного", "против обычн", "стал тратить больше", "стал больше тратить",
            "выросли расходы", "расходы выросли", "что подорожало", "выросли траты"):  # fmt: skip
        args = {}
        if re.search(r"\b(в|за)\s+(январ|феврал|март|апрел|ма[ейя]|июн|июл|август|сентябр|октябр|ноябр|декабр)", low):
            args["period"] = period_phrase(raw)
        return "get_spending_trends", args

    # --- справка об остатке: язык и вид ---
    if _has(low, "справк", "даведк") and not _has(low, "оборот", "абарот", "задолж", "долг"):
        args = {"kind": "certificate_account" if _has(low, "наличии счет", "что счет открыт", "о счете") else
                "certificate_balance"}  # fmt: skip
        if _has(low, "англ", "english", "для визы", "в посольство", "на визу"):
            args["language"] = "en"
        return "create_certificate_request", args

    # --- выписка с отбором и файлами ---
    if _has(low, "выписк", "выпиш") and not _has(low, "excel", "эксель", "ексель", "xlsx"):
        word = filter_word(raw)
        wants_file = _has(low, *FILE_WORDS)
        regular = _has(low, "поступлени", "регулярн", "каждый месяц", "паступленн")
        if word or wants_file or regular or _has(low, "по месяцам", "сводк"):
            args = {**_period(raw, low)}
            if word:
                args["word"] = word
            if _has(low, "поступлени", "приход", "паступленн"):
                args["direction"] = "income"
            elif _has(low, "списани", "расход"):
                args["direction"] = "expense"
            return "get_statement_report", args
    if _has(low, "поступлени", "приходит", "платит мне", "плацяць") and (word := filter_word(raw)):
        return "get_statement_report", {"word": word, "direction": "income", **_period(raw, low)}

    # --- расходы: сравнение категорий, группы, получатели ---
    spend = _has(low, *SPEND_WORDS)
    if _has(low, "кому") and _has(low, "плачу", "платил", "плачу чаще", "перевожу", "плачу больше"):
        sort = "count" if _has(low, "чаще", "часцей") else "amount"
        return "analyze_spending", {"group_by": "counterparty", "sort": sort, **_period(raw, low)}
    if spend and _has(low, "по месяцам", "помесячно", "па месяцах"):
        return "analyze_spending", {"group_by": "month", **_period(raw, low)}
    if spend and _has(low, "времен", "сезон", "зимой и летом", "по сезонам"):
        return "analyze_spending", {"group_by": "season", "period": "за год"}
    if spend or " на что " in padded or "куда " in low:
        cats = categories(low)
        if cats and not _has(low, "аренд", "арэнд", "налог", "зарплат", "поставщик"):
            return "analyze_spending", {"categories": cats[:2], **_period(raw, low)}
    return None
