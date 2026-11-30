"""Операция 30: справки (DRAFT). Заявка на справку — документ `request`. Справка об остатке и о наличии счёта
платная по тарифам банка: цену называет банк, подтверждение — кодом; остальные — кнопкой."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import Clarification, OpContext, OpResult
from apps.agent.tools.periods import Period, resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    bank_error_result,
    create_document_once,
    document_result,
    money,
    period_assumption,
    period_of,
    pick_account,
    wt,
)
from apps.common.agent_response import Option, ResponseView, ViewItem
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.money import Currency, format_date
from apps.common.moneylogic import add_months
from apps.common.operations import RiskClass

Kind = Literal["certificate_balance", "certificate_turnover", "certificate_no_debt", "certificate_account"]


class CertificateInput(OpInput):
    kind: Kind = Field(default="certificate_balance", description="Какая справка: об остатках, оборотах, без долгов")
    account_id: str | None = Field(default=None, description="Счёт acc_…; не указан — расчётный BYN")
    as_of: date | None = Field(default=None, description="На какую дату (для справки об остатках)")
    period: str | None = Field(default=None, description="Период для справки об оборотах: «за год»")
    language: Literal["ru", "en"] = Field(default="ru", description="Язык справки: en — на английском (для визы)")


# период в реплике назван хоть как-то: тогда его вправе пересказать и модель («с января по март»)
PERIOD_SAID_RE = re.compile(
    r"январ|феврал|март|апрел|(?<![а-я])ма[йяе](?![а-я])|июн|июл|август|сентябр|октябр|ноябр|декабр|квартал|месяц|недел|"
    r"полгод|полугод|(?<![а-я])год|начал[ао]\s+год|\d{1,2}\.\d{1,2}|\d{4}|за\s+вс[её]"
)
# для чего справка — только словами человека: «для визы», «в посольство», «для налоговой»
FOR_RE = re.compile(
    r"(?<![а-яё])для\s+(?!меня|себя|нас|ип(?![а-яё])|сч[её]т|карт|начала|того)[а-яё-]{3,30}"
    r"(?:\s+(?!(?:за|по|со|на|об|до|от|нужн\w*|надо|пожалуйста|срочно)(?![а-яё]))[а-яё-]{3,30})?",
    re.IGNORECASE,
)
TO_RE = re.compile(
    r"(?<![а-яё])в\s+(?:посольств|консульств|визов|налогов|имнс|суд|банк|исполком|фсзн)[а-яё]*(?:\s+центр)?(?![а-яё])",
    re.IGNORECASE,
)
# что предложить, когда период не назван: месяцев назад от сегодняшнего дня; None — с начала года
PERIOD_PRESETS: tuple[tuple[str, int | None], ...] = (
    ("months_3", 3),
    ("months_6", 6),
    ("this_year", None),
    ("months_12", 12),
)


LANGUAGE_SAID_RE = re.compile(r"английск|англ(?![а-я])|english|англиской|на\s+англ|по-английски")


_LANG_LEAD = (
    r"(?:а|и|ну|нет|не|лучше|давай(?:те)?|можно|нужна|нужен|нужно|сделай(?:те)?|пожалуйста|справк[ауи]|даведк[ау]|язык|хочу|чтобы|была|было|будет|"
    r"ее|её|эту|мне|тогда|же|только|зрабі|зраби|трэба)"
)
LANGUAGE_FIX_RE = re.compile(
    rf"^(?:{_LANG_LEAD}[\s,]+)*(?:(?P<ru>(?:на|по)?[\s-]*(?:русск|рус(?![а-я])|руск)[а-я]*|russian)|"
    rf"(?P<en>(?:на|по)?[\s-]*англ[а-я]*|english))(?:[\s,]+(?:язык[а-я]*|справк[а-я]*|{_LANG_LEAD}))*[\s.!?]*$",
    re.IGNORECASE,
)


def language_fix(text: str) -> str | None:
    """«на русском», «нужна на английском» следом за заявкой на справку — её язык: «ru», «en» или None."""
    m = LANGUAGE_FIX_RE.match((text or "").strip())
    return None if m is None else "ru" if m.group("ru") else "en"


def said_purpose(text: str) -> str:
    """«для визы», «в посольство» из реплики человека — или пусто: выдумывать цель нельзя."""
    m = FOR_RE.search(text or "") or TO_RE.search(text or "")
    return re.sub(r"\s+", " ", m.group(0)).strip().lower() if m else ""


def named_period(ctx: OpContext, args: CertificateInput) -> Period | None:
    """Период справки об оборотах: ответ на вопрос, слова человека. Модель вправе лишь пересказать названное; сам период
    помощник не выдумывает (круг 2, п. 33: «за год» — я таких слов не говорил)."""
    answer = ctx.session.resolved
    if answer.get("date_from") and answer.get("date_to"):
        a, b = date.fromisoformat(str(answer["date_from"])), date.fromisoformat(str(answer["date_to"]))
        return Period(min(a, b), max(a, b), str(answer.get("period_phrase") or ""), True)
    said = ctx.session.message or ""
    found = resolve_period(said, ctx.today)
    if found.explicit and found.date_from < ctx.today:
        return found
    if args.period and (not said.strip() or PERIOD_SAID_RE.search(said.lower())):
        told = period_of(ctx, args.period, None, None)
        return told if told.explicit and told.date_from < ctx.today else None
    return None


def ask_period(ctx: OpContext) -> OpResult:
    options = []
    for i, (name, months) in enumerate(PERIOD_PRESETS, start=1):
        start = date(ctx.today.year, 1, 1) if months is None else add_months(ctx.today, -months)
        label = wt(f"certificate_periods.{name}")
        options.append(
            Option(
                id=f"o{i}",
                label=texts.t(
                    "clarify.period.option",
                    period_name=label,
                    date_from=format_date(start),
                    date_to=format_date(ctx.today),
                ),
                payload={"date_from": start.isoformat(), "date_to": ctx.today.isoformat(), "period_phrase": label},
            )
        )
    options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
    question = wt("certificate_periods.question")
    return OpResult(status="clarification", brief=question, clarification=Clarification(
        topic="period", question=question, reason=wt("certificate_periods.why"), options=options,
        operation="create_certificate_request"))  # fmt: skip


async def create_certificate_request(ctx: OpContext, args: CertificateInput) -> OpResult:
    result = OpResult()
    period = named_period(ctx, args) if args.kind == "certificate_turnover" else None
    if args.kind == "certificate_turnover" and period is None:
        return ask_period(ctx)
    acc = await pick_account(ctx, args.account_id, Currency.BYN, "create_certificate_request")
    if isinstance(acc, OpResult):
        return acc
    details: dict = {"kind": args.kind, "account_id": acc.id, "language": args.language}
    # «на русском» следом за заявкой: для чего справка, человек уже сказал — берётся из прежней заявки
    if purpose := said_purpose(ctx.session.message) or str(ctx.session.resolved.get("certificate_for") or ""):
        details["comment"] = purpose
    if period is not None:
        period = Period(period.date_from, min(period.date_to, ctx.today), period.phrase, True)
        if period.phrase:
            period_assumption(result, period)
        details.update({"date_from": period.date_from.isoformat(), "date_to": period.date_to.isoformat()})
    else:
        details["as_of"] = (args.as_of or ctx.today).isoformat()
    try:
        doc = await create_document_once(
            ctx, "create_certificate_request", DocumentDraftInput(type="request", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    what = wt(f"certificates.{args.kind}")
    if doc.details.get("language") == "ru" and language_fix(ctx.session.message) == "ru":
        what = texts.t("money.certificate.in_russian", certificate=what)  # язык попросили — он в первой строке
    brief = texts.t("operations.create_certificate_request.brief", certificate=what)
    if doc.fee and doc.fee > 0:  # цена — из тарифов банка, в самом документе
        result.keep_template = True  # цену справки нельзя потерять в пересказе модели
        f_fee = ctx.facts.money(texts.t("money.labels.certificate_fee"), doc.fee, doc.currency, step=ctx.step_id,
                                event=ctx.gw.last_event_id)  # fmt: skip
        result.fact_ids.append(f_fee.id)
        result.summary_lines.append(texts.t("money.certificate.paid", fee=money(doc.fee, doc.currency)))
    if doc.details.get("language") == "en":
        message = ctx.session.message or ""
        chosen = bool(message.strip()) and not LANGUAGE_SAID_RE.search(message.lower())  # прямой вызов язык назвал сам
        why = said_purpose(ctx.session.message)
        if chosen:  # язык выбрал помощник: говорим об этом и предлагаем русский
            result.summary_lines.append(texts.t("money.certificate.language_chosen", why=why) if why else
                                        texts.t("money.certificate.language_chosen_plain"))  # fmt: skip
            result.keep_template = True
            result.view = ResponseView(items=[ViewItem(
                key="language", title_text=texts.t("money.certificate.language_item"),
                action_label=texts.t("money.certificate.language_ru"),
                action_text=texts.t("money.certificate.language_ask"))])  # fmt: skip
        else:
            result.summary_lines.append(texts.t("money.certificate.language_en"))
    result.summary_lines.append(texts.t("money.certificate.file"))
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="create_certificate_request",
    catalog_no=30,
    risk=RiskClass.DRAFT,
    input_model=CertificateInput,
    handler=create_certificate_request,
    description_for_model=(
        "Заявка на справку банка: об остатках (можно на английском — language=en), о наличии счёта, об оборотах "
        "за период, об отсутствии задолженности. Платную справку человек подтверждает кодом, цену называет банк. "
        "«Закажи справку об остатках», «справка об остатке на английском»."
    ),
    section="service",
    wave=2,
    example="Закажи справку об остатках",
    intent=r"справк|даведк",
)
