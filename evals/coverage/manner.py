"""«Человек»-модель сказала то и так (Б). Живая клетка проверяет свой вид, только если первая реплика его и показывает.

Модель в роли отходит от приказа: вместо «позови сотрудника» просит кредит, пропущенное поле называет сразу, «опечатки» пишет без
единой опечатки (первый живой круг). Клетка с такой репликой проверяла бы не то — поэтому код смотрит на реплику до отправки: просьбы
из цели в ней нет, названо то, чего называть нельзя, или числа выдуманы — её переписывают, а не вышло и с третьего раза, говорит
заготовка (запись об этом помнит: `spoke`). Манеру, которую можно дописать (опечатки, транслит, распознавание речи), дописывает код.
"""

# ruff: noqa: E501  — длинные строки: списки начал слов

from __future__ import annotations

import random
import re

from evals.coverage.grid import NO_OP, Cell, Talk
from evals.sim import persons

# Начала слов, без которых просьбы в реплике нет. Списки щедрые: лишняя заготовка дешевле, чем клетка не о том.
ASKS: dict[str, str] = {
    "get_balances": "деньг денег остат баланс счет средств бабк бабл бабос сколько скок",
    "search_transactions": "операц движен плат списан поступ выписк истори трат капал утек",
    "forecast_balance": "хват прогноз дотян остан",
    "analyze_cashflow": "доход расход приш уш сравн поступ трат заработ",
    "export_statement": "выписк",
    "find_counterparty": "реквизит унп iban данн",
    "reconcile_counterparty": "свер взаиморасч расчет",
    "get_document_status": "подпис документ неподпис статус висит",
    "list_obligations": "налог взнос обязательн фсзн бюджет",
    "list_incoming_invoices": "счет оплат поставщик торчу долж",
    "list_debtors": "долж долг заплат оплат торч",
    "get_acquiring_income": "терминал эквайринг",
    "get_tariffs_and_limits": "стоит комисс тариф бер цен сколько скок лимит дерут",
    "get_fx_rates": "курс доллар евро валют бакс",
    "list_cards": "карт",
    "compare_cards": "карт",
    "get_loan_info": "кредит",
    "analyze_spending": "трач трат уш уход расход потрат деньг бабк слил слив",
    "get_spending_trends": "больше трат трач вырос раст расход",
    "find_savings": "эконом сниз сократ ужат переплач меньше дешев лишн",
    "daily_digest": "сегодн сводк коротк нового новен дела",
    "get_my_requisites": "реквизит реки унп iban",
    "get_statement_report": "выписк",
    "check_payee": "провер пробе пробь надеж доверя благонад риск мошен обман чист кида",
    "export_payment_iso": "iso исо 20022",
    "get_payment_order_pdf": "печат пдф pdf бумаг платежк платежн",
    "get_overdraft": "овердрафт овер",
    "change_overdraft": "овердрафт овер",
    "create_payment_draft": "плат перевед перевод перевес отправ кин скин закин перечисл",
    "repeat_payment": "повтор такой еще прошл столько снова",
    "schedule_payment": "кажд регуляр ежемесяч автоплат автомат",
    "create_payment_batch": "счет пакет",
    "create_own_transfer": "себе карт личн вывес вывод",
    "create_salary_payment": "зарплат сотрудник работник люд",
    "issue_invoice": "счет",
    "create_fx_order": "куп прода обмен доллар евро валют бакс",
    "create_deposit_order": "депозит вклад процент отлож",
    "create_loan_repayment": "кредит досроч",
    "create_credit_request": "кредит заем займ овер",
    "order_card": "карт",
    "change_tariff_plan": "пакет тариф план",
    "set_assistant_rule": "правил предупр запас меньше остан следи",
    "create_reminder": "напомн напомин маякн",
    "cancel_document": "отмен аннул убер убр убий убей удал сним снят снять нуж отозв",
    "create_counterparty": "добав занес внес завед завест запиш сохран справочник",
    "create_budget_payment": "налог взнос фсзн бюджет подоход",
    "create_certificate_request": "справк бумаг бумаж",
    "manage_card": "карт",
    "handoff_to_operator": "операт сотрудник человек живым живого консультант специалист менеджер поддержк соедин",
    "create_batch_from_file": "ведомост таблиц табличк файл списк эксел excel",
}
FOREIGN = ("english", "belarusian")  # начала слов там другие: манеру проверяют буквы
SLANG = ("кин", "скок", "бабк", "бабл", "бабос", "че ", "чё ", "чо ", "шо ", "скин", "башл", "капн", "капал", "торч", "здаров", "глян", "дерут", "бакс", "тыщ", "закин", "плиз")
GENERIC = {"рублей", "рубля", "рубль", "копеек", "каждого", "каждый", "месяц", "месяца", "числа", "число", "завтра", "будет"}


def asked(cell: Cell, text: str, prepared: str = "") -> bool:
    """Просьба из цели в реплике есть: хотя бы одно начало слова из списка операции; на чужом языке — из заготовки клетки."""
    if cell.op == NO_OP or cell.op not in ASKS:
        return True
    low = text.lower().replace("ё", "е")
    if cell.kind in FOREIGN:
        words = _content(prepared)
        return not words or any(w in low for w in words)
    stems = ASKS[cell.op].split()
    if cell.kind == "translit":  # начала слов — той же латиницей; пишут её по-разному, поэтому первые четыре буквы
        low, stems = _latin(low), [_latin(s)[:5] for s in stems]
    # короткое начало слова — только в начале слова, от четырёх букв — где угодно: «заплати», «безопасн»
    return any(s in low if len(s) > 3 else re.search(rf"(?<!\w){re.escape(s)}", low) for s in stems)


STOP = {"please", "want", "need", "with", "from", "that", "this", "have", "ruble", "rubles", "account", "month", "every", "would", "like", "could", "bank", "much", "what", "which",
        "show", "make", "рублёў", "рублеў", "будзе", "мяне", "маіх", "мае", "калі", "гэта"}  # fmt: skip


def _content(text: str) -> set[str]:
    """Начала содержательных слов заготовки: по ним видно, что реплика на чужом языке — о том же."""
    return {w[:5].replace("ё", "е") for w in re.findall(r"[a-zа-яёўі]{4,}", text.lower()) if w not in STOP}


def _latin(text: str) -> str:
    out = persons.translit(text, random.Random(0))
    for a, b in (("kh", "h"), ("ts", "c"), ("shch", "sch"), ("j", "y"), ("yu", "u"), ("ya", "a"), ("yo", "e"), ("'", "")):
        out = out.replace(a, b)
    return out


def named(hidden: str, text: str) -> bool:
    """В реплике названо поле, которого называть нельзя: число цифрами или словами, имя."""
    from evals.coverage.cells_goal import in_words

    low = text.lower().replace("ё", "е")
    digits = re.sub(r"(?<=\d)[   ](?=\d{3}(?!\d))", "", low)
    for n in re.findall(r"\d+", hidden):
        if re.search(rf"(?<!\d){n}(?!\d)", digits) or (len(n) < 5 and f" {in_words(int(n))} " in f" {low} "):
            return True
    words = [w for w in re.findall(r"[а-яa-z]{4,}", hidden.lower().replace("ё", "е")) if w not in GENERIC]
    return any(w[: max(4, len(w) - 2)] in low for w in words)


def _numbers(text: str) -> set[str]:
    flat = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}(?!\d))", "", text)
    return {n.lstrip("0") for n in re.findall(r"\d+", flat) if len(n) > 1}


def invented(talk: Talk, text: str) -> set[str]:
    """Числа, которых в цели нет: «зарплата по 1 850 каждому», «кредит на 15 000» — человек-модель их выдумала."""
    told = [talk.goal, talk.order, *(t.say for t in talk.turns)]
    if talk.deed is not None:
        told += [talk.deed.goal, talk.deed.phrase(), *(p.answer for p in talk.deed.parts)]
    return _numbers(text) - _numbers(" ".join(told))


def fits(cell: Cell, talk: Talk, text: str) -> bool:
    """Реплика «человека» годится: просит о том, что в цели, чисел не выдумывает и молчит о том, что велено пропустить."""
    prepared = talk.turns[0].say if talk.turns else ""
    return asked(cell, text, prepared) and not invented(talk, text) and not any(named(h, text) for h in talk.hide)


def dress(cell: Cell, text: str, rng: random.Random) -> str | None:
    """Реплика в манере клетки; None — манеры в ней нет и кодом её не дописать: нужна заготовка."""
    from evals.coverage.cells_goal import as_heard

    low = text.lower()
    if cell.kind == "typos":
        return persons.typos(persons.typos(text, rng), rng)
    if cell.kind == "translit":
        return persons.translit(text, rng) if re.search(r"[а-яё]", low) else text
    if cell.kind == "voice":
        return as_heard(text)
    if cell.kind == "english" and re.search(r"[а-яё]", low):
        return None
    if cell.kind == "belarusian" and not re.search(r"[ўі]", low):
        return None
    if cell.kind == "very_long" and len(text) < 500:
        return None
    if cell.kind == "slang" and not any(s in f"{low} " for s in SLANG):
        return None
    return text


__all__ = ["ASKS", "asked", "dress", "fits", "invented", "named"]
