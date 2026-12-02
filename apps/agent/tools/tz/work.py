"""Документы в работе банка из ТЗ: на подписи, в обработке, приостановлены, отклонены (отчёт 11:39: К1, К5, С6, С9).

Одно место, где решается, на каком этапе документ, какие этапы спросил человек, какие документы ещё спишут деньги
(прогноз их учитывает, а не говорит «других списаний нет») и на какой счёт получателя банк уже ответил «счёт закрыт»
(предупреждение у платежа, который идёт туда же). Всё — из статуса, примечания банка и реквизитов документа.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from apps.agent.tools.context import OpContext

# этапы документа — в порядке жизни документа
STAGES = ("draft", "ready", "accepted", "held", "rejected", "executed")
# группы, о которых спрашивают словами: «что на подписи», «что висит в обработке», «отклонённые», «исполненные»
GROUPS: dict[str, tuple[str, ...]] = {
    "sign": ("draft", "ready"),
    "work": ("accepted", "held"),
    "rejected": ("rejected",),
    "executed": ("executed",),
}
A = r"(?<![а-яё])"
GROUP_RE: dict[str, re.Pattern[str]] = {
    "sign": re.compile(A + r"(?:на\s+подпис\w*|(?:жд[её]т|ждут|ожида\w*)\s+(?:\S+\s+){0,2}?подпис\w*|неподписанн\w*|не\s+подписан\w*|в\s+очеред\w*\s+на\s+подпис\w*|(?:какие|покажи|мои|есть\s+ли|список|сколько|что\s+в)\s+(?:\S+\s+){0,2}?черновик\w*)"),
    "work": re.compile(A + r"(?:в\s+обработк\w*|обрабатыва\w*|вис(?:ит|ят|ел\w*)|в\s+работе|принят\w*\s+банк\w*|банк\s+(?:уже\s+)?принял|(?:ещ[её]\s+)?не\s+исполн\w*|приостанов\w*|задерж\w*|заблокир\w*|в\s+пути)"),
    "rejected": re.compile(A + r"(?:отклон\w*|отказа\w*|отказ(?![а-яё])|вернул\w*|не\s+прош[её]л\w*|не\s+прошл\w*)"),
    "executed": re.compile(A + r"(?:(?<!не\s)исполненн\w*|проведенн\w*|провед[её]н\w*|успешн\w*)"),
}
WHY_RE = re.compile(A + r"(?:почему|причин\w*|из-за\s+чего|за\s+что|в\s+ч[её]м\s+дело)")
CLOSED_RE = re.compile(r"AC04|сч[её]т\w*\s+получател\w*\s+закрыт|закрыт", re.IGNORECASE)


def stage(doc: Any) -> str:
    """На каком этапе документ: черновик, ждёт подписи, принят, приостановлен, отклонён, исполнен."""
    status = doc.status.value
    if status == "EXECUTED":
        return "executed"
    if status == "REJECTED":
        return "rejected"
    if status in ("ACCEPTED", "SIGNED"):
        return "held" if doc.details.get("bank_note") else "accepted"
    return "ready" if doc.details.get("ready_to_sign") else "draft"


def low(text: str) -> str:
    return (text or "").lower().replace("ё", "е")


def asked_groups(message: str) -> list[str]:
    """Какие группы документов назвал человек — в порядке, в каком их показывать первыми. Пусто — не назвал:
    «где мой платёж?» — всё, что в работе, и последний исполненный."""
    text = low(message)
    found = [(m.start(), name) for name, rx in GROUP_RE.items() if (m := rx.search(text))]
    groups = [name for _, name in sorted(found)]
    if WHY_RE.search(text) and "rejected" in groups:
        groups = ["rejected", *[g for g in groups if g != "rejected"]]  # «почему отклонили» — сначала отказ и его причина
    return groups


async def documents(ctx: OpContext) -> tuple[list[Any], str | None]:
    """Документы клиента, кроме отменённых и истёкших, — один запрос к банку."""
    docs, ev = await ctx.gw.tracked("list_documents", limit=500)
    return [d for d in docs if d.status.value not in ("CANCELLED", "EXPIRED") and d.payee is not None], ev


def closed_twin(doc: Any, docs: list[Any]) -> Any | None:
    """Отклонённый документ на тот же счёт получателя с причиной «счёт закрыт» (AC04): платёж туда же отклонят снова."""
    if doc.payee is None or stage(doc) in ("rejected", "executed"):
        return None
    for other in docs:
        if other is doc or other.payee is None or stage(other) != "rejected":
            continue
        if other.payee.iban == doc.payee.iban and CLOSED_RE.search(str(other.details.get("bank_note") or "")):
            return other
    return None


def still_debits(doc: Any) -> bool:
    """Документ ещё спишет деньги: ждёт подписи (с суммой) или принят банком и не исполнен."""
    return doc.amount is not None and doc.amount > 0 and stage(doc) in ("draft", "ready", "accepted", "held")


def in_bank(doc: Any) -> bool:
    """Документ уже в банке (принят, проверяется): спишется без новой подписи, если банк его не отклонит."""
    return stage(doc) in ("accepted", "held")


# --- условия человека в прогнозе: «если заплачу только аренду, налоги и взносы» (С6) -------------------------------
CATEGORIES: dict[str, tuple[str, str]] = {
    # ключ: (слова в реплике, слова в назначении или имени получателя)
    "rent": (r"аренд\w*", r"аренд"),
    "tax": (r"налог\w*|подоходн\w*|имнс", r"налог|имнс|подоходн"),
    "fszn": (r"взнос\w*|фсзн|соцстрах\w*|пенсион\w*", r"взнос|фсзн"),
    "telecom": (r"связ[ьи]\w*|интернет\w*|телефон\w*|мобильн\w*", r"связ|интернет|телефон"),
    "salary": (r"зарплат\w*|заработн\w*", r"зарплат|заработн"),
    "utilities": (r"коммунал\w*|электроэнерги\w*|отоплени\w*", r"коммунал|электроэнерг|отоплен"),
    "transport": (r"перевоз\w*|доставк\w*|логистик\w*", r"перевоз|доставк|логист"),
}
ONLY_RE = re.compile(A + r"(?:только|лишь|исключительно|кроме\s+этого\s+ничего)")


def conditions(message: str, said: str | None = None) -> list[str]:
    """Что человек сказал, что заплатит: «только аренду, налоги и взносы», «на обычную аренду и связь». Порядок — как в
    реплике. `said` — условия, переданные операции явно (разбор модели); иначе — из слов реплики."""
    text = low(said or message)
    found = [(m.start(), key) for key, (words, _) in CATEGORIES.items() if (m := re.search(A + r"(?:" + words + r")", text))]
    return [key for _, key in sorted(found)]


def category_of(purpose: str, name: str) -> str | None:
    text = low(f"{purpose} {name}")
    for key, (_, marks) in CATEGORIES.items():
        if re.search(marks, text):
            return key
    return None


def fits(conds: list[str], purpose: str, name: str) -> bool:
    return not conds or category_of(purpose, name) in conds


def amount_of(doc: Any) -> Decimal:
    return doc.amount if doc.amount is not None else Decimal("0.00")
