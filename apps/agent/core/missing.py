"""Просьба понятна, а одного поля не хватает: один вопрос с вариантами вместо «не нашёл» и «не понял» (карта покрытия, «ответ на
вопрос»): счёт без покупателя, платёж ISO без номера, новый получатель без счёта, регулярный платёж без получателя или суммы, «все
деньги Савицкому» без глагола.

Вопрос задаёт операция или код — по словам человека; названное уже сейчас не теряется. Получатель прошлых дел молча не берётся.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import expected, intent, payees, purposes, wishes
from apps.agent.core.references import spoken
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification
from apps.agent.tools.ops.cancel_target import option
from apps.agent.tools.ops.payment import ALL_MONEY_RE
from apps.agent.tools.periods import DATE_RE, resolve_period
from apps.common.agent_response import Option
from apps.common.bank import BankError

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

ISO_OPTIONS = 4
IBAN_RE = re.compile(r"(?<![A-Z0-9])BY\d{2}(?:\s?[A-Z0-9]{4}){6}(?![A-Z0-9])")
UNP_RE = re.compile(r"(?<!\d)\d{9}(?!\d)")
FORM_NAME_RE = re.compile(r"(?<![А-ЯЁа-яё])(?P<name>(?:ООО|ОАО|ЗАО|ОДО|ЧУП|ЧТУП|УП|ИП|ЧУО|КФХ|ТАА|ААТ|ЗАТ|ПУП)\s+(?:[«\"„][^»\"“]{2,80}[»\"“]|[А-ЯЁ][\w.-]+(?:\s+(?!(?:УНП|УНН|УПН|БИК|IBAN|[Сс]ч[её]т|[Бб]анк|[Аа]дрес|[Дд]оговор)(?![А-Яа-яЁёA-Za-z]))[А-ЯЁ][\w.-]*){0,3}))")
QUOTED_RE = re.compile(r"[«\"„](?P<name>[^»\"“]{2,80})[»\"“]")


_NOT_A_NAME = (
    r"(?:(?:на|за|в|во|по|от|до|с|со|у|мне|нам|его|ее|ему|ей|им|это|этот|этому|тому|кому|чтобы|что|и|а|или|byn|бел|бн|сегодня|завтра|давай|опять|снова|еще|один|одну|плиз|срочно|быстро|пожалуйста)|"
    r"(?:клиент|покупател|заказчик|контрагент|фирм|компани|человек|людям|оплат|сумм)[а-яё]*|нов(?:ый|ого|ые|ых|ую)|руб(?:л[а-яё]*)?|белорусск[а-яё]*)(?![а-яё])"
)
# имя, названное рядом со словом «счёт»: «выставь счёт Пупкинзону 300», «счёт для Рогов и копыт», «выстави Пупкинзону счёт»
STRANGER_RE = re.compile(
    rf"(?<![а-я])счет\s+(?:для\s+)?(?!{_NOT_A_NAME})[«\"]?[а-яёa-z][а-яёa-z-]{{2,}}|"
    rf"(?<![а-я])(?:выстав|выпиш|сдела|создай|оформ)\w*\s+(?!{_NOT_A_NAME})[«\"]?[а-яёa-z][а-яёa-z-]{{2,}}\s+счет(?![а-я])"
)


# «Найти платёж» — подсказка первого экрана: ни суммы, ни получателя, ни дня
FIND_PAYMENT_RE = re.compile(
    r"^(?:(?:пожалуйста|можешь|можно|помоги|помогите|хочу|надо|нужно|мне|а)[\s,]+)*(?:найди(?:те)?|найти|поищи(?:те)?|поискать|отыщи(?:те)?|отыскать|ищу|знайсци|знайдзи(?:це)?)\s+"
    r"(?:(?:мне|пожалуйста|какой-?(?:то|нибудь)?|один|нужный|старый|мой|свой)\s+)*(?:плат[её]ж\w*|перевод\w*|операци\w*|списани\w*|транзакци\w*|оплат\w*|плацеж\w*)(?:[\s,]+пожалуйста)?[\s.!?]*$"
)
FIND_DAYS = 365  # названы сумма или получатель, а день — нет: ищем за год


def _find_payment(run: Run) -> bool:
    run.allowed_drafts = set()
    run.clarification = Clarification(
        topic="reference", question=texts.t("missing.find"), reason=texts.t("missing.find_why"),
        options=[Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"})], operation="search_transactions",
    )  # fmt: skip
    run.clarify_call = ToolCall(id=f"ask_{run.turn}", name="search_transactions", arguments={})
    return True


async def find_answer(orch: Orchestrator, run: Run, pending: Any) -> bool | None:
    """Ответ на «какой платёж найти?»: сумма, получатель или день — ищем по ним. None — это не ответ, а другая просьба."""
    from apps.agent.core import answers

    text = run.raw_message or run.message
    if intent.stops(text) or answers.pay_command(text) or intent.allowed_drafts(text) or answers.kind(text, "reference") is not None:
        return None
    today = orch.clock.today()
    period = resolve_period(text, today)
    amounts = [a for a in intent.user_amounts(DATE_RE.sub(" ", text)) if a > 0]
    try:
        named = payees.distinct(payees.mentions(text, await payees.book(run)))
        words = re.sub(r"[^\wа-яё\s«»\"-]", " ", text).strip()
        if not named and not amounts and not period.explicit and 0 < len(words.split()) <= 3:
            named = [m.counterparty for m in await run.gw.search_counterparties(words) if m.score >= 0.6][:1]
    except BankError:
        return None
    args: dict[str, Any] = {"direction": "debit"}
    if period.explicit:
        args |= {"date_from": period.date_from.isoformat(), "date_to": period.date_to.isoformat()}
    if len(amounts) == 1:
        args["amount"] = f"{amounts[0]:.2f}"
    if len(named) == 1:
        run.session.labeler.register_counterparty(named[0].name, named[0].unp, named[0].iban)
        args["query"] = named[0].name
    elif not amounts and not period.explicit:
        if "?" in text or not 0 < len(words.split()) <= 3 or intent.new_request(text, free_topic=True):
            return None
        orch._ask_again(run, pending, "")  # «ромашке», «абракадабра»: такого получателя нет — тот же вопрос, а не общая справка
        return False
    if "date_from" not in args:
        args |= {"date_from": (today - timedelta(days=FIND_DAYS)).isoformat(), "date_to": today.isoformat()}
    run.session.pending = None
    run.allowed_drafts, run.code_only = set(), True
    run.resume_call = ToolCall(id=f"code_{run.turn}", name="search_transactions", arguments=args)
    run.log.emit("clarification", "user", input={"answer": text[:120], "topic": pending.topic}, result_brief=text[:120])
    return True


async def fill(orch: Orchestrator, run: Run) -> bool:
    """True — вопрос задан, ход закончен. False — обычный путь (возможно, с готовым вызовом, который спросит сам)."""
    if run.code_calls or run.resume_call is not None or run.qa or run.view.attachment is not None or run.reference_span is not None:
        return False
    if FIND_PAYMENT_RE.match(spoken(run.message).strip()):
        return _find_payment(run)
    if await _all_money(run):
        return False
    name = expected.wanted(run) if "?" not in run.message else None
    if name not in ("issue_invoice", "schedule_payment") or await _named(run) and name == "issue_invoice":
        return False
    amounts = [a for a in intent.user_amounts(run.message) if a > 0]
    amount = {"amount": f"{amounts[0]:.2f}"} if len(amounts) == 1 else {}
    if name == "issue_invoice":
        if not re.search(r"(?<![а-я])(?:выстав|выпиш|сдела|зраби|создай|оформ)", spoken(run.message)) or STRANGER_RE.search(spoken(run.message)):
            return False  # «выставь счёт Пупкинзону»: имя названо, но его нет в справочнике — «не нашёл» со списком
        what = purposes.goods(run.message, "") or purposes.from_words([run.message])
        return _call(run, name, {"action": "issue", **amount, **({"description": what[:200]} if what else {})})
    if await expected.schedule(run) is not None:
        return False  # понятно всё: вызов соберёт код без вопросов
    text = expected.words(run)
    day = expected.month_day(text)
    if day is None:
        return False
    cps = await _named(run)
    if len(cps) > 1:
        return False
    sums = [a for a in intent.user_amounts(expected.DAY_RE.sub(" ", spoken(text))) if a > 0]
    what = purposes.from_words([text], cps[0].name if cps else "")
    args = {"action": "create", "day": day, **({"amount": f"{sums[0]:.2f}"} if len(sums) == 1 else {}), **({"purpose": expected.purpose_text(what)[:210]} if what else {})}
    if cps:
        run.session.labeler.register_counterparty(cps[0].name, cps[0].unp, cps[0].iban)
        args["counterparty_id"] = cps[0].id
    elif re.search(r"(?<![а-я])(?:аренд|арэнд)", spoken(text)):
        args["category"] = "rent"  # «плати аренду 5-го числа каждый месяц»: кому вы платите аренду, банк знает; двое — операция спросит
    return _call(run, name, args)


async def _named(run: Run) -> list[Any]:
    try:
        return payees.distinct(payees.mentions(run.message, await payees.book(run)))
    except BankError:
        return []


def _call(run: Run, name: str, args: dict[str, Any]) -> bool:
    run.view.last_counterparty_id = None if "counterparty_id" not in args else run.view.last_counterparty_id
    run.allowed_drafts = {name}
    run.resume_call = ToolCall(id=f"code_{run.turn}", name=name, arguments=args)
    return False


async def _all_money(run: Run) -> bool:
    """«все деньги савицкому олегу»: глагола нет, а просьба ясна — платёж на весь остаток своих денег."""
    low = spoken(run.message)
    if run.allowed_drafts or "?" in run.message or not ALL_MONEY_RE.search(low) or intent.user_amounts(run.message):
        return False
    if wishes.QUESTION_RE.search(low) or wishes.READ_RE.search(low) or wishes.PAST_RE.search(low) or len(low.split()) > 12:
        return False
    try:
        book = await payees.book(run)
    except BankError:
        return False
    found = [m for m in payees.mentions(run.message, book) if payees.sure(run.message, m)]
    cps = payees.distinct(found)
    if len(cps) != 1:
        return False
    run.session.labeler.register_counterparty(cps[0].name, cps[0].unp, cps[0].iban)
    run.allowed_drafts = {"create_payment_draft"}
    run.resume_call = ToolCall(id=f"code_{run.turn}", name="create_payment_draft", arguments={"counterparty_id": cps[0].id})
    return True


# --- платёж в международном формате: какой ------------------------------------------------------------------------------------
async def which_payment(run: Run, operation: str, question: str) -> bool:
    """«Выгрузи платёж в формате ISO 20022», а какой — не сказано: последние платежи на выбор."""
    try:
        docs = await run.gw.list_documents(limit=100)
    except BankError:
        docs = []
    rows = sorted((d for d in docs if d.type == "payment_order" and d.status.value != "CANCELLED"), key=lambda d: d.created_at, reverse=True)[:ISO_OPTIONS]
    for d in rows:
        run.facts.text(texts.label("doc_number"), d.number, step=None, event=run.gw.last_event_id)
        if d.amount is not None:
            run.facts.money(texts.label("doc_amount"), d.amount, d.currency, step=None, event=run.gw.last_event_id)
        if d.payee is not None:
            run.session.labeler.register_counterparty(d.payee.name, d.payee.unp, d.payee.iban)
    run.allowed_drafts = set()
    run.clarification = Clarification(
        topic="reference", question=question, reason=texts.t("missing.which_why"), options=[option(d, n) for n, d in enumerate(rows, start=1)], operation=operation,
    )  # fmt: skip
    run.clarify_call = ToolCall(id=f"ask_{run.turn}", name=operation, arguments={})
    return True


def number_answer(text: str) -> str:
    """Ответ — один номер документа: «156», «№ 156», «платёж 156»."""
    m = re.fullmatch(r"(?:(?:№|no|номер\w*|документ\w*|плат[её]ж\w*|инструкци\w*)\s*)*(\d{2,10})[\s.!]*", spoken(text).strip())
    return m.group(1) if m else ""


# --- новый получатель: чего не хватает ------------------------------------------------------------------------------------------
TOLD_NAME_RE = re.compile(
    r"(?:получател|контрагент|поставщик|клиент|фирм|компани|атрымальник|пастаўшчык)[а-яёў]*\s+(?!(?:по|с|со|из|от|на|в|для|через|без|мне|нам|новый|нового|новую|ещ[её]|пожалуйста|плиз|унп|упн|сч[её]т|iban|by\s?\d|и|а|как|туда|сюда|в\s+справочник)(?![а-яё]))"
    r"(?P<name>[А-ЯЁA-Zа-яё][\w«»\"&.-]*(?:\s+(?!(?:унп|упн|сч[её]т|р/с|iban|by\s?\d|пожалуйста|в|на|по|с)(?![а-яё]))[\w«»\"&.-]+){0,4})",
    re.IGNORECASE,
)


def parts(text: str) -> dict[str, str]:
    """Что из реквизитов названо: название, УНП, счёт."""
    iban = IBAN_RE.search(text.upper())
    rest = text[: iban.start()] + " " + text[iban.end() :] if iban else text
    unp = UNP_RE.search(rest)
    name = FORM_NAME_RE.search(rest) or QUOTED_RE.search(rest)
    out = {"iban": re.sub(r"\s", "", iban.group(0)) if iban else "", "unp": unp.group(0) if unp else "", "name": name.group("name").strip() if name else ""}
    if out["name"].startswith("ИП "):
        out["kind"] = "individual_entrepreneur"
    return {k: v for k, v in out.items() if v}


def new_payee(run: Run, text: str) -> bool:
    """«Добавь нового получателя ООО „Ромашка-Плюс“, УНП …», а счёта нет: названное запомнили, не хватает — спросили."""
    known = parts(text)
    told = TOLD_NAME_RE.search(text)
    if not known.get("name") and told and not told.group("name").isdigit():
        known["name"] = told.group("name").strip(" .,«»\"")  # «добавь контрагента Гамма-Плюс»: имя и без ООО
    run.allowed_drafts = {"create_counterparty"}
    run.resume_call = None
    run.clarification = _ask_payee(run, known)
    return True


def _ask_payee(run: Run, known: dict[str, str]) -> Clarification:
    need = [texts.t(f"missing.payee_{k}") for k in ("name", "unp", "iban") if not known.get(k)]
    if known.get("unp"):
        run.facts.text(texts.t("plain.unp_label"), known["unp"], step=None, event=None, source="user")
    key = "payee_named" if known.get("name") else "payee"
    run.clarify_call = ToolCall(id=f"ask_{run.turn}", name="create_counterparty", arguments=dict(known))
    return Clarification(
        topic="other", question=texts.t(f"missing.{key}", name=known.get("name", ""), fields=", ".join(need)), reason=texts.t("missing.payee_why"),
        options=[], operation="create_counterparty",
    )  # fmt: skip


def payee_answer(run: Run, pending: Any) -> bool | None:
    """Ответ с недостающими реквизитами. True — всё есть, вызов готов; False — спросили остальное; None — реквизитов в ответе нет."""
    text = run.raw_message or run.message
    said = parts(text)
    known = {k: str(v) for k, v in (pending.call_args or {}).items() if v}
    if not said and not known.get("name") and known and re.fullmatch(r"[А-ЯЁA-Z][\w\s.«»\"-]{2,80}", text.strip()) and "?" not in text:
        said = {"name": text.strip(" .")}
    if not said:
        return None
    merged = {**known, **said}
    run.allowed_drafts = {"create_counterparty"}
    run.root_message = pending.root or pending.message
    # реквизиты — слова человека из всех его ответов: операция сверит с ними каждую цифру (Р-09)
    whole = f"{pending.message}\n{text}"
    run.view.human_messages = [*run.view.human_messages, *whole.split("\n")]
    if merged.get("name") and merged.get("iban") and merged.get("unp"):
        run.session.pending = None
        run.resume_call = ToolCall(id=f"code_{run.turn}", name="create_counterparty", arguments=merged)
        return True
    run.message = run.view.message = whole
    run.rounds, run.prev_question = 0, pending.question
    run.clarification = _ask_payee(run, merged)
    return False
