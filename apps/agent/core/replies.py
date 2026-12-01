"""Ответ своими словами на вопрос помощника: валюта, период, получатель (карта покрытия, «ответ на вопрос», 30.11).

Что в ответе названо, понимает код — по тому же справочнику и тому же разбору периодов, что и в первой реплике. Иначе «нет, 70
баксов» становилось платежом на 70,00 BYN, «за октябрь» — последними тридцатью днями, а «лапа-фарм за вакцины» — отказом.
"""

# ruff: noqa: E501  — длинные строки: пояснения к коду

from __future__ import annotations

import re
from datetime import date
from typing import Any

from apps.agent.core import expected, intent, payees, purposes, takeback
from apps.agent.tools.ops.payment import FOREIGN_AMOUNT_RE
from apps.agent.tools.periods import resolve_period
from apps.common.bank import BankError


def in_currency(text: str, asked: str) -> str | None:
    """«нет, 70 баксов» на вопрос о сумме: просьба с этой суммой в валюте — её заново спросят про пересчёт, а не возьмут 70 как
    рубли. Валюты в ответе нет — None."""
    said = FOREIGN_AMOUNT_RE.search(text)
    if said is None or len(FOREIGN_AMOUNT_RE.findall(text)) != 1:
        return None
    if FOREIGN_AMOUNT_RE.search(asked):
        return FOREIGN_AMOUNT_RE.sub(lambda _: said.group(0), asked, count=1)
    return f"{asked}, {said.group(0)}"


def period(text: str, today: date) -> dict[str, str] | None:
    """«за октябрь», «с 1 по 10 ноября», «за прошлую неделю» на вопрос о периоде — эти даты."""
    found = resolve_period(text, today)
    if not found.explicit:
        return None
    return {"date_from": found.date_from.isoformat(), "date_to": found.date_to.isoformat(), "period_phrase": text.strip(" .!")}


async def payee(run: Any, text: str) -> dict[str, str] | None:
    """Получатель из справочника, названный точно, — ответ на «кому платим?»; «за вакцины» рядом — назначение. Опечатка,
    двое или новое дело с глаголом — None."""
    drafts = intent.allowed_drafts(text, verbless=False)
    # «Чистый круг, по ним и платим», «платим Чистому кругу»: слово «платим» без суммы — не новое дело, а тот же ответ
    if "?" in text or drafts - {"create_payment_draft"} or (drafts and intent.user_amounts(text)):
        return None
    try:
        book = await payees.book(run)
    except BankError:
        return None
    found = payees.distinct(takeback.names(text, [m for m in payees.mentions(text, book) if payees.sure(text, m)], book))
    if len(found) != 1:
        return None
    cp = found[0]
    run.session.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    named = re.search(r"(?<![а-яё])(?:за|оплат\w*|назначени\w*)(?![а-яё])", text.lower())
    said = (purposes.from_words([text]) if named else "") or _after_for(text)  # «я сказал нить-связь»: назначения тут нет
    return {"counterparty_id": cp.id, **({"purpose": expected.purpose_text(said)[:210]} if said else {})}


def _after_for(text: str) -> str:
    m = re.search(r"(?<![а-яё])(за\s+[а-яё][^,.!?]{2,120})$", text.strip(" .!"), re.IGNORECASE)
    return m.group(1) if m else ""
