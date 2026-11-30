"""Второе дело той же реплики: «переведи Бондарю 148 за ремонт, и подскажите, сколько сейчас денег на счёте».

Живой круг карты покрытия (30.11, вид «два дела в одной фразе»): документ готовился, а вопрос рядом терялся почти всегда —
после документа ход заканчивался. Вопрос-чтение, который человек задал в той же реплике и на который в этом ходе не
отвечали, доводит код. Документов отсюда не бывает; о втором документе, который не подготовлен, говорится прямо.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core.references import spoken
from apps.agent.llm.base import ToolCall

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

_ASK = (
    r"(?:сколько|скока|скок|кольки|какой|какая|какие|каков\w*|покажи\w*|показать|скажи\w*|сказать|подскажи\w*|напиши\w*|пришли\w*|скинь\w*|дай(?:те)?|узнать|глян\w*|посмотр\w*|"
    r"напомни\w*|пакажы\w*|скажы\w*|падкаж\w*|подкаж\w*|интересует|хочу\s+(?:знать|видеть|увидеть|понять)|нужно\s+знать|что\s+(?:с|по|у\s+меня))"
)
_GAP = r"(?:\s+(?!" + _ASK + r"(?![а-я]))[^\s.!?]+){0,7}?\s+"  # до предмета вопроса — без другого вопроса между ними
BALANCE_RE = re.compile(
    r"(?<![а-я])" + _ASK + _GAP + r"(?:денег|деньг\w*|средств|грошай|остат\w*|баланс\w*|(?:на|у)\s+(?:\S+\s+){0,3}?(?:счет[еу]|рахунку)|доступно)"
    r"|(?:(?<![а-я])и|плюс|,|[.!?;]|также|еще|заодно)\s+(?:мой\s+|текущий\s+|весь\s+)?(?:остаток|баланс)(?:\s+(?:на|по|моего)\s+\S+){0,2}(?=$|[\s,.!?])"
)
NOT_BALANCE_RE = re.compile(
    r"(?<![а-я])(?:уш\w+|ушло|потрат\w*|трат\w*|трач\w*|заплат\w*|оплат\w*|перев[её]?л\w*|перечисл\w*|списал\w*|списан\w*|пришл\w*|поступ\w*|дадут|выйдет|стоит|стоить|долж[ен]\w*|хват\w*|осталось\s+(?:выплат|плат|погас)|"
    r"вклад\w*|депозит\w*|кредит\w*|овердрафт\w*|карт\w+|стоимост\w*|комисси\w*)(?![а-я])"
)
MY_REQ_RE = re.compile(r"(?<![а-я])(?:мои|мое|наши|свои|моими|маи)\s+(?:\S+\s+){0,2}?(?:реквизит\w*|рэквизит\w*)|реквизит\w*\s+(?:моего|нашего|своего|для\s+(?:договор|клиент|заказчик|оплат|перечислен))|номер\s+(?:моего|нашего|своего)\s+(?:\S+\s+){0,2}?сч[её]т")
FX_RE = re.compile(r"(?<![а-я])курс\w*\s+(?:\S+\s+){0,2}?(?:доллар|далар|евро|еўра|валют|usd|eur|бакс)|(?:доллар|евро)\s+(?:по\s+)?(?:чем|чём|какой\s+курс)")
ENOUGH_RE = re.compile(r"(?<![а-я])хват(?:ит|ает)\s+(?:\S+\s+){0,2}?(?:денег|средств|грошай|ли)(?:\s+[^.!?]{0,60})?|(?<![а-я])хопиць\s+(?:ли|ці)[^.!?]{0,60}")
TAX_RE = re.compile(r"(?<![а-я])(?:какие|когда|что|сколько|якия|кали)\s+(?:[^\s.!?]+\s+){0,5}?(?:налог\w*|взнос\w*|обязательн\w+\s+плат|падатк\w*)")
UNSIGNED_RE = re.compile(r"(?<![а-я])(?:какие|что|сколько|есть\s+ли)\s+(?:[^\s.!?]+\s+){0,6}?(?:не\s*подписан\w*|неподписан\w*|жд[уе]т\s+подпис\w*|жд[уе]т\s+(?:моей|вашей)\s+подпис\w*)")
DEBTORS_RE = re.compile(r"(?<![а-я])(?:кто|хто)\s+(?:[^\s.!?]+\s+){0,4}?(?:должен|должны|не\s+(?:за|о)?платил\w*|задолжал\w*)")
BILLS_RE = re.compile(r"(?<![а-я])(?:какие|сколько|что\s+за)\s+(?:[^\s.!?]+\s+){0,4}?сч[её]т(?:а|ов)\s+(?:[^\s.!?]+\s+){0,4}?(?:оплат\w*|не\s*оплачен\w*|к\s+оплате|висят)")


def asks(text: str) -> list[ToolCall]:
    """Вопросы реплики, на которые отвечает чтение: по одному вызову на вопрос, в порядке реплики."""
    low = spoken(text)
    found: list[tuple[int, str, dict[str, Any]]] = []
    for m in BALANCE_RE.finditer(low):
        rest = re.split(r"[.!?;,]|\sи\s", low[m.end() :], maxsplit=1)[0]  # «сколько денег я потратил» — не остаток
        if not NOT_BALANCE_RE.search(m.group(0) + rest):
            found.append((m.start(), "get_balances", {}))
            break
    for rx, name, args in (
        (MY_REQ_RE, "get_my_requisites", {}),
        (FX_RE, "get_fx_rates", {}),
        (TAX_RE, "list_obligations", {}),
        (UNSIGNED_RE, "get_document_status", {"only_unsigned": True}),
        (DEBTORS_RE, "list_debtors", {}),
        (BILLS_RE, "list_incoming_invoices", {}),
    ):
        m = rx.search(low)
        if m is not None:
            found.append((m.start(), name, dict(args)))
    m = ENOUGH_RE.search(low)
    if m is not None and "?" in text or (m is not None and re.search(r"(?<![а-я])(?:хватит|хватает|хопиць)\s+(?:\S+\s+){0,2}?ли", m.group(0))):
        found.append((m.start(), "forecast_balance", {"period": m.group(0)}))  # type: ignore[union-attr]
    found.sort(key=lambda x: x[0])
    return [ToolCall(id=f"second_{i}", name=n, arguments=a) for i, (_, n, a) in enumerate(found)]


# чтение, которое уже показало то же самое
COVERS = {
    "get_balances": {"get_balances", "daily_digest"},
    "list_obligations": {"list_obligations", "create_budget_payment"},
    "list_incoming_invoices": {"list_incoming_invoices", "create_payment_batch"},
    "get_document_status": {"get_document_status", "cancel_document"},
    "forecast_balance": {"forecast_balance", "daily_digest"},
}
LIMIT = 2


def both(text: str, read_name: str, drafts: set[str]) -> bool:
    """В реплике и прямая просьба о документе, и вопрос: чтение не отменяет просьбы («переведи 90 себе, и мои реквизиты»)."""
    from apps.agent.core import intent

    plain = intent.draft_asked_plainly(text) & drafts
    return bool(plain) and bool(intent.user_amounts(text)) and any(c.name == read_name for c in asks(text))


async def finish(orch: Orchestrator, run: Run) -> None:
    """После хода: вопросы этой же реплики, на которые ещё не ответили, — чтением. Вопрос, ошибка, отказ — не трогаем."""
    if run.error is not None or run.refusal is not None or run.clarification is not None or run.gave_up:
        return
    if run.qa or run.direct is not None or run.request.option_id or not run.steps or run.view.attachment is not None:
        return
    text = run.raw_message or run.message
    calls = asks(text)
    if not calls:
        return
    done = {s.operation for s in run.steps}
    todo = [c for c in calls if not (COVERS.get(c.name, {c.name}) & done) and orch.registry.get(c.name) is not None]
    if not todo or (len(calls) == 1 and not run.drafts and len(done) >= 2):
        return
    if not run.drafts and not (done - {"find_counterparty"}):
        return
    first = list(run.summary_lines)
    added: list[list[str]] = []
    for call in todo[:LIMIT]:
        known = set(run.summary_lines)
        _results, stop = await orch._execute(run, [call])  # noqa: SLF001 — тот же ход, тот же счётчик шагов
        if stop or run.error is not None or run.clarification is not None:
            run.error, run.clarification = None, None  # второе дело не удалось — первое от этого не хуже
            added.append([texts.t("clarify.second_failed")])
            break
        added.append([line for line in run.summary_lines if line not in known])
    # первая строка каждого ответа — сразу: иначе второй ответ уходит в «Подробнее», и человек его не видит
    heads, tails = [b[0] for b in added if b], [line for b in added for line in b[1:]]
    run.summary_lines = [*first[:1], *heads, *first[1:], *tails]
    run.keep_template = True
