"""Второе дело той же реплики: «переведи Бондарю 148 за ремонт, и подскажите, сколько сейчас денег на счёте».

Живой круг карты покрытия (30.11, вид «два дела в одной фразе»): документ готовился, а вопрос рядом терялся почти всегда —
после документа ход заканчивался. Вопрос-чтение, который человек задал в той же реплике и на который в этом ходе не
отвечали, доводит код. Документов отсюда не бывает; о втором документе, который не подготовлен, говорится прямо.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core.references import spoken
from apps.agent.core.wishes import clauses
from apps.agent.explain import answer_rules
from apps.agent.llm.base import ToolCall
from apps.common.bank import BankError
from apps.common.money import format_money, q
from apps.common.operations import RiskClass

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


def past(low: str) -> bool:
    """«Когда последний раз платил взносы»: спрашивают о прошлом платеже, а не о календаре."""
    from apps.agent.core import last_paid

    return bool(last_paid.LAST_RE.search(low) and last_paid.PAID_RE.search(low))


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
        if m is not None and not (rx is TAX_RE and past(low)):
            found.append((m.start(), name, dict(args)))
    from apps.agent.core import intent

    # «хватит ли денег заплатить ковалёву 100?» — ответил расчёт платежа; прогноз рядом сказал бы «не хватит» о другом
    counted = intent.about_payment(text) is not None and bool(intent.user_amounts(text))
    m = None if counted else ENOUGH_RE.search(low)
    if m is not None and "?" in text or (m is not None and re.search(r"(?<![а-я])(?:хватит|хватает|хопиць)\s+(?:\S+\s+){0,2}?ли", m.group(0))):
        found.append((m.start(), "forecast_balance", {"period": m.group(0)}))  # type: ignore[union-attr]
    found.sort(key=lambda x: x[0])
    return [ToolCall(id=f"second_{i}", name=n, arguments=a) for i, (_, n, a) in enumerate(found)]


# чтение, которое уже показало то же самое
# у банка из ТЗ те же ответы дают свои операции: остаток — tz_money, прогноз — tz_forecast, документы в работе —
# tz_payments (track), реквизиты — tz_open; без них второе дело звалось общей операцией, которой у банка нет, и в ответе
# появлялась ложная строка «на второй вопрос ответить не получилось» (C2, 02.12)
COVERS = {
    "get_balances": {"get_balances", "daily_digest", "tz_money"},
    "list_obligations": {"list_obligations", "create_budget_payment"},
    "list_incoming_invoices": {"list_incoming_invoices", "create_payment_batch"},
    "get_document_status": {"get_document_status", "cancel_document", "tz_payments"},
    "forecast_balance": {"forecast_balance", "daily_digest", "tz_forecast"},
    "get_my_requisites": {"get_my_requisites", "tz_open"},
}
LIMIT = 2


# дела без суммы, названные вещью: «нужна справка из банка: сколько сейчас денег на счёте» — справка, а не остаток
NEEDS_PAPER = {
    "create_certificate_request": re.compile(
        r"(?<![а-я])(?:нужн[аыо]|нужен|закажи\w*|заказать|сдела\w*|хочу|хотел\w*|получить|выда\w*|оформи\w*|дайте|дай|можно|патрэбна|замов\w*)\s+(?:[^\s.!?]+\s+){0,3}?(?:справк|даведк)\w*"
    ),
    "create_reminder": re.compile(
        r"(?<![а-я])(?:напомни(?:те)?|нагадай(?:це)?)(?![а-я])(?![\s,]+(?:мне[\s,]+)?(?:пожалуйста[\s,]+)?(?:сколько|какой|какая|какие|мои|мой|реквизит))|"
        r"(?:нужн\w*|хочу|поставь\w*|сдела\w*|созда\w*|завед\w*|добав\w*)\s+(?:[^\s.!?]+\s+){0,3}?напоминани\w*"
    ),
}


# бумагу называют: откуда, какая и для кого. «Справка: кому, какие, сколько» без этого — вопрос («дай справку» = «подскажи»)
PAPER_SURE_RE = re.compile(
    r"(?<![а-я])(?:(?:из|от|в|у)\s+(?:\S+\s+)?банк\w*|официальн\w*|на\s+бланке|с\s+печат\w+|закаж\w*|заказ(?:ать|ыва\w*)|замов\w*|оформ\w*|"
    r"для\s+(?:\S+\s+)?(?:виз\w*|посольств\w*|консульств\w*|налогов\w*|имнс|суда|тендер\w*|партн[её]р\w*|контрагент\w*|арендодател\w*|лизинг\w*|нотариус\w*|"
    r"бухгалтер\w*|кредит\w*|друг\w+\s+банк\w*|фсзн|госорган\w*)|в\s+(?:посольств\w*|консульств\w*|налогов\w*|имнс|суд|фсзн)|"
    r"на\s+(?:английск\w*|русск\w*|белорусск\w*)|об?\s+(?:остатк\w*|оборот\w*|отсутстви\w*|движени\w*)|что\s+(?:у\s+меня\s+)?нет\s+долг\w*)(?![а-я])"
)
INFO_PAPER_RE = re.compile(
    r"(?:справк|даведк)\w*\s*(?:[^.!?]{0,60}?[:—–-]\s*|(?:по|про|о|об|насч[её]т|аб|пра)\s+[^.!?]{0,80}?[\s,:—–-]\s*)"
    r"(?:кому|кто|каму|хто|какие|какой|какая|якия|яки|сколько|скока|кольки|когда|кали|где|что|чего|на\s+что|куда)(?![а-я])"
)


def info_not_paper(low: str) -> bool:
    """«Нужна справка по моим счетам у поставщиков: кому я должен и какие счета висят» — спрашивают, бумаги не просят."""
    return bool(INFO_PAPER_RE.search(low)) and not PAPER_SURE_RE.search(low)


def papers(text: str) -> set[str]:
    """Бумага или напоминание, о которых просят прямо: вопрос рядом («…сколько сейчас денег на счёте») их не отменяет."""
    from apps.agent.core import intent, wishes

    low = spoken(text)
    known = intent.allowed_drafts(text) | wishes.wished(text)
    if info_not_paper(low):
        known = known - {"create_certificate_request"}
    return {op for op, rx in NEEDS_PAPER.items() if op in known and rx.search(low)}


def both(text: str, read_name: str, drafts: set[str]) -> bool:
    """В реплике и прямая просьба о документе, и вопрос: чтение не отменяет просьбы («переведи 90 себе, и мои реквизиты»)."""
    from apps.agent.core import intent

    if info_not_paper(spoken(text)):
        drafts = drafts - {"create_certificate_request"}
    if any(op in drafts and rx.search(spoken(text)) for op, rx in NEEDS_PAPER.items()):
        return True
    plain = intent.draft_asked_plainly(text) & drafts
    if not plain:
        # «сколько денег на счетах и подготовь налог 325»: просьба видна в своей части, вопрос — в своей
        plain = {op for part in clauses(text) for op in intent.draft_asked_plainly(part)} & drafts
    return bool(plain) and bool(intent.user_amounts(text)) and any(c.name == read_name for c in asks(text))


_SELF = r"(?:себе|мне|сабе)(?:\s+на\s+(?:личную\s+|свою\s+|мою\s+|собственную\s+)?карт(?:у|очку))?"
SELF_PART_RE = re.compile(
    r"(?P<a>\d[\d ]*(?:[.,]\d{1,2})?)\s*(?:byn|руб\w*|р\.?)?\s+" + _SELF + r"(?![а-я])|(?<![а-я])" + _SELF + r"\s+(?P<b>\d[\d ]*(?:[.,]\d{1,2})?)(?:\s*(?:byn|руб\w*|р\.?))?",
    re.IGNORECASE,
)


def self_part(text: str) -> tuple[str, str] | None:
    """«переведи 100 себе и 50 ковалёву за аренду» → («100», «переведи и 50 ковалёву за аренду»). Одна сумма — не два дела."""
    from apps.agent.core import intent

    m = SELF_PART_RE.search(text)
    if m is None or len(intent.user_amounts(text)) != 2:
        return None
    amount = (m.group("a") or m.group("b")).strip()
    rest = re.sub(r"\s+(?:и|а|,)\s+", " ", f"{text[: m.start()]} {text[m.end() :]}", count=1).strip()
    return (amount, rest) if len(intent.user_amounts(rest)) == 1 else None


_LOCK_RE = re.compile(r"(?<![а-я])(?P<un>раз|адз)?(?:за)?бл[ао]к[иі]р(?:уй(?:те|це)?|овать|аваць)(?![а-я])")
_LIMIT_RE = re.compile(r"(?<![а-я])л[иі]м[иі]т\w*")


def card_pair(text: str) -> list[ToolCall]:
    """«заблокируй карту и поставь лимит 500»: два действия с картой, оба названы (круг проверяющих 3, А4). Иначе — пусто."""
    from apps.agent.core import intent

    low = spoken(text)
    lock, limit, sums = _LOCK_RE.search(low), _LIMIT_RE.search(low), [a for a in intent.user_amounts(text) if a > 0]
    if lock is None or limit is None or len(sums) != 1 or not re.search(r"(?<![а-я])карт\w*", low):
        return []
    if re.search(r"(?<![а-я])(?:не|или|либо|если|ці|кали)(?![а-я])", low):
        return []
    calls = [(lock.start(), {"action": "unblock" if lock.group("un") else "block"}), (limit.start(), {"action": "set_limit", "new_limit": f"{sums[0]:.2f}"})]
    return [ToolCall(id=f"card_{i}", name="manage_card", arguments=args) for i, (_, args) in enumerate(sorted(calls, key=lambda x: x[0]))]


async def pair(orch: Orchestrator, run: Run) -> list[ToolCall]:
    """Два перевода в одной фразе — себе и другому: оба вызова с их суммами ставит код. Иначе суммы путаются: «переведи 100
    себе и 50 ковалёву» готовило Ковалёву 100 (круг проверяющих 2, п. 11). Получатель неясен — пусто, обычный путь."""
    from apps.agent.core import expected

    text = run.message
    if "?" in text or run.qa or run.view.attachment is not None:
        return []
    if "manage_card" in run.allowed_drafts and (cards := card_pair(text)):
        return cards
    part = self_part(text)
    if part is None or not ({"create_own_transfer", "create_payment_draft"} & run.allowed_drafts):
        return []
    said, run.message = run.message, part[1]
    try:
        slots = await expected.payments(run)
    finally:
        run.message = said
    if len(slots) != 1 or slots[0].one is None or slots[0].amount is None:
        return []
    args = {"counterparty_id": slots[0].one.id, "amount": f"{slots[0].amount:.2f}"}
    if slots[0].purpose:
        args["purpose"] = expected.purpose_text(slots[0].purpose)
    own = intent_amount(part[0])
    pay = ToolCall(id="pair_pay", name="create_payment_draft", arguments=args)
    move = ToolCall(id="pair_self", name="create_own_transfer", arguments={"amount": own, "personal_income": True})
    return [move, pay] if said.find(part[0]) < said.find(intent_word(slots[0].amount, said)) else [pay, move]


def intent_amount(words: str) -> str:
    from apps.agent.core import intent

    return f"{intent.user_amounts(words)[0]:.2f}"


def intent_word(amount: Any, text: str) -> str:
    from apps.agent.core import intent

    return next((text[a:b] for a, b, v in intent.amount_spans(text) if v == amount), "")


# строки об остатке и о том, на что его хватит, посчитаны по одному документу: рядом с двумя они противоречат друг другу
REST_RE = re.compile(r"(?:На счёте останется|Своих денег (?:не )?останется)[^\n]*$")
WARN_RE = re.compile(r"(?:Проверка получателя|Похоже|Столько же|В этом месяце|За [а-я]+ \d{4} вы|Такой же|Такой черновик|Регулярный платёж|Обратите внимание)")
SINGLE_RE = re.compile(r"^(?:Хватит и на «|На «[^»]+» \()")


SENTENCE_RE = re.compile(r"(?<=[а-яёA-Za-z»)\d%]{2}[.!?])\s+(?=[А-ЯЁ«])")  # «г. Минска» — не конец фразы


ENOUGH_TAX_RE = re.compile(
    r"(?<![а-я])(?:хватит|хватает|хопиць|останется)\s+(?:(?:ли|мне|потом|после|этого|тогда|денег|и|еще|затем)\s+){0,5}на\s+(?:\S+\s+){0,2}?"
    r"(?:подоходн|падаходн|налог|падатк|падатак|взнос|узнос|фсзн)"
)


def _short(doc: Any) -> str:
    """«№ 170 — 50,00 BYN, ИП Ковалёв Сергей Михайлович»: документ одной строкой."""
    who = doc.payee.name if doc.payee is not None else doc.title or texts.t_or(f"doc_kinds.{doc.type}", texts.t("doc_kinds.other"))
    if not doc.amount:
        return texts.t("second.doc_plain", doc_number=doc.number, who=who)
    return texts.t("second.doc", doc_number=doc.number, amount=format_money(doc.amount, doc.currency), who=who)


async def _several_drafts(run: Run) -> None:
    """Два и больше документов в одном ответе: у каждого — номер и строка, остаток считается после всех, а не после каждого."""
    from apps.agent.tools.wave2.common import rest_text

    docs = [d for d, _ in run.drafts]
    warned: dict[str, list[str]] = {}
    tails: list[str] = []
    at = 0
    for block, op in zip(run.summary_blocks, run.summary_block_ops, strict=False):
        if not block:
            continue
        if run_risk(op) and at < len(docs):
            number = docs[at].number
            at += 1
            rest = [x for line in block if (x := REST_RE.sub("", line).strip()) and not SINGLE_RE.match(line)]
            rest = [texts.t("second.numbered", doc_number=number, text=x[:1].lower() + x[1:]) if x.startswith("Сумма") else x for x in rest]
            warned[number] = [x for x in rest if WARN_RE.match(x)]
            tails += [x for x in rest if not WARN_RE.match(x)]
        else:
            tails += block
    lead = texts.t("second.ready", count=len(docs))
    run.facts.count(texts.label("drafts_count"), len(docs), step=None, event=None, source="calc")
    accounts = {_account(d) for d in docs if d.amount is not None}
    same = len(accounts) == 1 and None not in accounts and len({d.currency for d in docs}) == 1
    if same and all(d.amount is not None for d in docs):
        currency = docs[0].currency
        total = q(sum((d.total_debit if d.total_debit is not None else d.amount + (d.fee or 0) for d in docs), Decimal("0")))
        try:
            bal = await run.gw.get_balance(next(iter(accounts)))
        except BankError:
            bal = None
        if bal is not None and bal.available >= total:
            after, overdraft = q(bal.available - total), bal.overdraft or Decimal("0")
            run.facts.money(texts.label("total"), total, currency, step=None, event=None, source="calc")
            label = "own_after" if overdraft else "balance_after"
            run.facts.money(texts.label(label), q(after - overdraft), currency, step=None, event=None, source="calc")
            if overdraft:
                run.facts.money(texts.label("available_after"), after, currency, step=None, event=None, source="calc")
            rest = rest_text(after, currency, overdraft)
            lead += " " + texts.t("second.together", total=format_money(total, currency), rest=rest)
    # предупреждение — рядом со своим документом: под общим списком не видно, к какому оно относится
    heads = [". ".join([_short(d), *[x.rstrip(".") for x in warned.get(d.number, [])]]) for d in docs]
    run.summary_lines = [lead, *heads, *dict.fromkeys(tails)]
    run.keep_lines = 1 + min(len(docs), 4)  # каждый документ и его предупреждение — в самом ответе, а не под «Подробнее»


def _account(doc: Any) -> str | None:
    if doc.fields is not None and doc.fields.from_account_id:
        return doc.fields.from_account_id
    return doc.payer.account_id if doc.payer is not None else None


def run_risk(op_name: str) -> bool:
    """Строки документа, а не чтения, которое попросили рядом с ним."""
    from apps.agent.tools.registry import build_registry

    op = build_registry().get(op_name)
    return op is not None and op.risk is RiskClass.DRAFT


async def _named_requisites(run: Run, text: str) -> ToolCall | None:
    """Просят реквизиты названного получателя (не свои) — чтение карточки."""
    from apps.agent.core import expected

    low = spoken(text)
    if not re.search(r"(?<![а-я])р[еэ]квизит", low) or MY_REQ_RE.search(low):
        return None
    one = await expected._one_payee(run, run.message)  # noqa: SLF001 — тот же разбор имён, что у первого дела
    return ToolCall(id="second_req", name="find_counterparty", arguments={"query": one.name}) if one is not None else None


def _room(line: str, heads: list[str]) -> tuple[str, list[str]]:
    """Строка документа и ответ на вопрос вместе не помещаются: из строки остаются первая и последняя фразы, середина — ниже.
    Иначе «сколько денег на счетах и подготовь налог» показывает документ, а остаток прячет в «Подробнее» (круг 3, А22)."""
    said = SENTENCE_RE.split(line)
    limit = answer_rules.LINE_LIMITS["confirmation_required"]
    if len(said) < 3 or answer_rules.visual_lines("\n".join([line, *heads])) <= limit:
        return line, []
    return f"{said[0]} {said[-1]}", [" ".join(said[1:-1])]


def _term_named(text: str) -> bool:
    """Человек назвал срок прогноза: «до конца месяца», «в декабре»."""
    from apps.agent.tools.wave2.forecast import SAID_TERM_RE

    return bool(SAID_TERM_RE.search(spoken(text)))


async def finish(orch: Orchestrator, run: Run) -> None:
    """После хода: вопросы этой же реплики, на которые ещё не ответили, — чтением. Вопрос, ошибка, отказ — не трогаем."""
    if run.error is not None or run.refusal is not None or run.clarification is not None or run.gave_up:
        return
    if len(run.drafts) >= 2 and len(run.summary_blocks) >= 2:
        # два документа — оба в первых строках: иначе второй уходит в «Подробнее», и человек думает, что готов один
        await _several_drafts(run)
        run.keep_template = True
    if run.qa or run.direct is not None or run.request.option_id or not run.steps or run.view.attachment is not None:
        return
    text = run.raw_message or run.message
    calls = asks(text)
    if not calls:
        return
    done = {s.operation for s in run.steps}
    if not run.drafts and not (done & {"find_counterparty", "check_payee"}) and await _named_requisites(run, text) is not None:
        # «покажите реквизиты Ковалёва, и сколько денег на счёте»: ответили на второе, первое не потерять
        calls.insert(0, await _named_requisites(run, text))  # type: ignore[arg-type]
    # модель могла прочитать остаток перед платежом, но в ответе остались только строки документа: человек его не увидел
    shown = set(run.summary_block_ops) if run.drafts else done
    if run.drafts and ENOUGH_TAX_RE.search(spoken(text)) and (said := [x for x in run.summary_lines if SINGLE_RE.match(x)]):
        # «оплати счёт … и скажи, хватит ли потом на подоходный»: на вопрос ответил сам платёж — его строка встаёт сразу под
        # документом, а прогноз до конца месяца рядом сказал бы «не хватит» о другом
        run.summary_lines = [run.summary_lines[0], *said, *[x for x in run.summary_lines[1:] if x not in said]]
        run.keep_template = True
        calls = [c for c in calls if c.name != "forecast_balance"]
    if "get_loan_info" in shown and not _term_named(text):
        # «когда платёж по кредиту и хватит ли денег»: хватит ли — уже сказано про этот платёж; прогноз до конца месяца назвал бы
        # рядом другую сумму
        calls = [c for c in calls if c.name != "forecast_balance"]
    todo = [c for c in calls if not (COVERS.get(c.name, {c.name}) & shown) and orch.registry.get(c.name) is not None]
    if not todo or (len(calls) == 1 and not run.drafts and len(done) >= 2):
        return
    if not run.drafts and not (done - {"find_counterparty"}) and not re.search(r"реквизит|рэквизит|унп|номер\s+сч", spoken(text)):
        return  # получателя только искали — главное дело ещё впереди; «нужны его реквизиты» — это и было дело
    first = list(run.summary_lines)
    added: list[list[str]] = []
    for call in todo[:LIMIT]:
        if run.read_lines.get(call.name):
            added.append(list(run.read_lines[call.name]))  # уже прочитано в этом ходе, но в ответ не попало
            continue
        known = set(run.summary_lines)
        _results, stop = await orch._execute(run, [call])  # noqa: SLF001 — тот же ход, тот же счётчик шагов
        if stop or run.error is not None or run.clarification is not None:
            run.error, run.clarification = None, None  # второе дело не удалось — первое от этого не хуже
            added.append([texts.t("clarify.second_failed")])
            break
        added.append([line for line in run.summary_lines if line not in known])
    # первая строка каждого ответа — сразу: иначе второй ответ уходит в «Подробнее», и человек его не видит
    heads, tails = [b[0] for b in added if b], [line for b in added for line in b[1:]]
    lead, rest = _room(first[0], heads[:1]) if run.drafts and first and heads else (None, [])
    run.summary_lines = [*([lead] if lead else first[:1]), *heads, *rest, *first[1:], *tails]
    run.keep_template = True
