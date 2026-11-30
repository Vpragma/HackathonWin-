"""Отбор операций чтения под реплику (docs/13, раздел 4, п. 5; пункт 8.6). В каждое обращение к модели уходят
описания всех операций — около 19 тысяч знаков. Отбор оставляет основные чтения (остаток, операции, статус
документа, получатель) и те, о которых говорит реплика. Неясно, о чём речь (короткий ответ, продолжение разговора,
ничего не совпало), — отдаём все: лучше длинная подсказка, чем не та операция.

Включается настройкой AGENT_TOOL_SELECTION=1; решение оставить — по прогону корпуса «до и после»
(work/ASSISTANT-QUALITY.md).
"""

from __future__ import annotations

import re

ALWAYS = frozenset({"get_balances", "search_transactions", "get_document_status", "find_counterparty"})

# слово реплики → операции чтения (корни; реплика сравнивается в нижнем регистре, «ё» как «е»)
GROUPS: tuple[tuple[re.Pattern[str], frozenset[str]], ...] = tuple(
    (re.compile(rx), frozenset(ops))
    for rx, ops in (
        (r"налог|фсзн|взнос|имнс|обязательн|календар|бюджет", ("list_obligations",)),
        (r"счет\w*\s+(на\s+оплату|№|\d)|входящ|счета\b|счетов|должник|должн[ыа]\s+мне|кто\s+мне\s+должен|дебитор",
         ("list_incoming_invoices", "list_debtors")),
        (r"курс|почем|доллар|евро|валют|usd|eur", ("get_fx_rates",)),
        (r"карт", ("list_cards", "compare_cards")),
        (r"реквизит|iban|мой\s+сч[её]т|свой\s+сч[её]т", ("get_my_requisites",)),
        (r"iso|pain|xml|20022", ("export_payment_iso",)),
        (r"печат|друк|бума[гж]|папер|pdf|пдф|платежк|плацежк", ("get_payment_order_pdf",)),
        (r"хватит|прогноз|останется|до\s+конца\s+месяца|к\s+концу", ("forecast_balance", "list_obligations")),
        (r"заработал|доход|выручк|приход|расход|оборот|квартал|полгода|за\s+год", ("analyze_cashflow",)),
        (r"выписк", ("export_statement", "get_statement_report")),
        (r"сверк|акт\s+свер", ("reconcile_counterparty",)),
        (r"эквайр|терминал|кассов", ("get_acquiring_income",)),
        (r"тариф|лимит|комисси", ("get_tariffs_and_limits",)),
        (r"нового|сводк|важн\w*\s+на\s+сегодня|за\s+день", ("daily_digest",)),
        (r"провер\w*\s+(получател|контрагент|компани|ип\b|ооо)|надежн|реестр|однодневк", ("check_payee",)),
        (r"трат|потратил|категор|куда\s+(ушл|уход)|на\s+что\s+(ушл|уход)", ("analyze_spending", "get_spending_trends")),
        (r"эконом|сэконом|сберечь", ("find_savings", "analyze_spending")),
        (r"кредит|займ|заем|долг\s+банку", ("get_loan_info",)),
        (r"отчет|итог\w*\s+за|сколько\s+(получил|пришло|ушло)", ("get_statement_report",)),
    )
)


def pick_read_ops(message: str, all_read: set[str], *, follow_up: bool) -> set[str]:
    """Операции чтения для этого хода: основные и названные репликой; неясно — все."""
    low = (message or "").lower().replace("ё", "е")
    if follow_up or len(re.findall(r"[а-яa-z0-9]+", low)) < 3:
        return set(all_read)
    picked: set[str] = set()
    for rx, ops in GROUPS:
        if rx.search(low):
            picked |= ops
    if not picked:
        return set(all_read)
    return (picked | ALWAYS) & set(all_read)
