"""Операция 52: платёжное поручение на бумаге (READ; docs/20, часть 2, п. 5).

«Распечатай платёжку № 58», «дай платёжку Ковалёву за ноябрь в PDF» — помощник находит свой документ и даёт кнопку:
файл собирает банк по пропуску человека (`GET /v1/documents/{id}/order.pdf`), документ не меняется. Документ чужой или
его нет — честный отказ; подходящих несколько — вопрос, наугад документ не выбирается. Форма учебная — так и подписана.
"""

# ruff: noqa: E501  — длинные строки: признаки слов человека

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from pydantic import Field

from apps.agent import texts
from apps.agent.core import intent, money_words, payees
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification, OpContext, OpResult, Shown
from apps.agent.tools.payee_match import refine, to_cyrillic
from apps.agent.tools.periods import resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import Assumption, Option, ResponseView, ViewFile
from apps.common.bank import EDITABLE_STATUSES, BankError, BankErrorCode, Counterparty, DocStatus, Document
from apps.common.money import format_date, format_money
from apps.common.operations import RiskClass
from apps.common.settings import WEB_PREFIX_BANK

NAME = "get_payment_order_pdf"
PRINTABLE = frozenset({"payment_order", "budget_payment", "own_transfer"})
DEFAULT_DAYS = 90
MAX_OPTIONS = 5
# слово начала фразы получателем не бывает: «Мне нужна платёжка по одному из переводов»
NOT_PAYEE_RE = re.compile(r"мне|меня|я|хочу|нужн\w*|надо|можно|здравствуй\w*|привет|добрый|день|прошу|пожалуйста|дай\w*|скинь|пришли\w*")
# отменённый и просроченный черновик печатать незачем: среди нескольких подходящих их не предлагаем
DEAD = (DocStatus.CANCELLED, DocStatus.EXPIRED)


class OrderPdfInput(OpInput):
    number: str | None = Field(default=None, max_length=20, description="Номер платёжки для человека: «58»")
    document_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Идентификатор doc_…")
    counterparty_query: str | None = Field(default=None, max_length=200, description="Получатель, если номера нет")
    period: str | None = Field(default=None, max_length=60, description="Когда: словами человека («за ноябрь»)")


@dataclass(frozen=True)
class Hit:
    """Документ найден; `note` — что помощник предположил по дороге (период словами человека)."""

    doc: Document
    note: str = ""


def _t(key: str, **values: Any) -> str:
    return texts.t(f"operations.{NAME}.{key}", **values)


def _say(line: str) -> OpResult:
    """Честный отказ или пояснение: одна строка, файла нет."""
    return OpResult(summary_lines=[line], brief=line, keep_template=True, summary_key="answer")


def _kind(doc: Document) -> str:
    return doc.title or texts.t_or(f"doc_kinds.{doc.type}", texts.t("doc_kinds.other"))


def _ask(topic: str, question: str, options: list[Option]) -> OpResult:
    return OpResult(
        status="clarification",
        brief=question,
        clarification=Clarification(topic=topic, question=question, reason=_t("why"), options=options, operation=NAME),
    )


def _ask_document(ctx: OpContext, docs: list[Document], ev: str | None, question: str = "question") -> OpResult:
    options = []
    for i, doc in enumerate(sorted(docs, key=lambda d: d.created_at, reverse=True)[:MAX_OPTIONS], start=1):
        if doc.payee is not None:
            ctx.labeler.register_counterparty(doc.payee.name, doc.payee.unp, doc.payee.iban)
        ctx.facts.text(texts.label("doc_number"), doc.number, step=ctx.step_id, event=ev)
        ctx.facts.date(texts.label("doc_date"), doc.created_at.date(), step=ctx.step_id, event=ev)
        if doc.amount is not None:
            ctx.facts.money(texts.label("doc_amount"), doc.amount, doc.currency, step=ctx.step_id, event=ev)
        label = _t(
            "option",
            doc_number=doc.number,
            date=format_date(doc.created_at.date()),
            amount=format_money(doc.amount, doc.currency) if doc.amount is not None else "",
            counterparty=doc.payee.name if doc.payee is not None else _kind(doc),
        )
        hint = texts.t_or(f"doc_status.{doc.status.value}.label", "") or None
        options.append(Option(id=f"o{i}", label=label, hint=hint, payload={"document_id": doc.id}))
    return _ask("reference", _t(question), options)


async def _recent(ctx: OpContext, question: str) -> OpResult:
    """Какую платёжку — не сказано или такого получателя нет: последние платежи на выбор, а не «не нашёл» и молчок."""
    docs, ev = await ctx.gw.tracked("list_documents", date_from=ctx.today - timedelta(days=DEFAULT_DAYS),
                                    date_to=ctx.today, limit=50)  # fmt: skip
    docs = [d for d in docs if d.type in PRINTABLE and d.status not in DEAD]
    return _ask_document(ctx, docs, ev, question) if docs else _say(_t("not_found"))


async def _payee(ctx: OpContext, query: str) -> list[Counterparty]:
    """Кого назвал человек: по метке, по справочнику, по самой реплике. Несколько — спросит вызывающий."""
    chosen = ctx.session.resolved.get("counterparty_id")
    if chosen:
        return [await ctx.gw.get_counterparty(str(chosen))]
    known = ctx.session.known.get(query.strip())
    if known is not None:
        return [known[0]]
    name = ctx.labeler.unmask_text(query).strip()
    matches = [m for m in await ctx.gw.search_counterparties(name) if m.score >= 0.85]
    found = refine(matches, name, ctx.session.message)
    if found:
        return [m.counterparty for m in found]
    book = await ctx.gw.directory()
    return payees.distinct([m for m in payees.mentions(f"{name} {ctx.session.message}", book) if m.level == 3])


def _period(ctx: OpContext, phrase: str | None) -> tuple[date, date, str]:
    """Период словами человека; не назван — последние три месяца. Третье значение — сама фраза."""
    period = resolve_period(phrase or ctx.session.message, ctx.today, default_days=DEFAULT_DAYS)
    if period.explicit:
        return period.date_from, period.date_to, period.phrase
    return ctx.today - timedelta(days=DEFAULT_DAYS), ctx.today, ""


async def _by_payee(ctx: OpContext, args: OrderPdfInput) -> Hit | OpResult:
    """Платёжка получателю за период: одна — она; несколько — вопрос с датами и суммами; ни одной — честно."""
    cps = await _payee(ctx, args.counterparty_query or "")
    if len(cps) > 1:
        options = []
        for i, cp in enumerate(cps[:MAX_OPTIONS], start=1):
            ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
            label = texts.t("clarify.counterparty.option", counterparty=cp.name, unp=cp.unp or "—")
            options.append(Option(id=f"o{i}", label=label, payload={"counterparty_id": cp.id}))
        return _ask("counterparty", _t("question_payee"), options)
    if not cps:
        query = ctx.labeler.unmask_text(args.counterparty_query or "").strip()
        said = [x[:4].lower() for x in capitalized(ctx.session.message or "")]
        named = not NOT_PAYEE_RE.fullmatch(query.lower()) and any(x in query.lower() for x in said)
        return _say(_t("not_found")) if named else await _recent(ctx, "question_recent")
    cp = cps[0]
    ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    a, b, phrase = _period(ctx, args.period)
    docs, ev = await ctx.gw.tracked("list_documents", date_from=a, date_to=b, limit=200)
    mine = [d for d in docs if d.payee is not None and d.payee.id == cp.id and d.type in PRINTABLE]
    said = [x for x in intent.user_amounts(ctx.session.message or "") if x > 0]
    live = [d for d in mine if d.status not in DEAD] or mine
    live = [d for d in live if d.amount in said] or live
    live = _by_purpose(ctx, live) or live
    if live and LAST_RE.search(intent.spoken(ctx.session.message or "")):
        live = [max(live, key=lambda d: d.created_at)]
    if not live:
        for value in (a, b):
            ctx.facts.date(texts.label("doc_date"), value, step=ctx.step_id, event=ev)
        return _say(_t("not_found_payee", counterparty=cp.name, date_from=format_date(a), date_to=format_date(b)))
    if len(live) > 1:
        return _ask_document(ctx, live, ev)
    note = ""
    if phrase:
        note = texts.t("assumptions.period", phrase=phrase, date_from=format_date(a), date_to=format_date(b))
    return Hit(live[0], note)


def _by_purpose(ctx: OpContext, docs: list[Document]) -> list[Document]:
    """«платёжку за аренду», «по доставке» — документы, в назначении которых есть это слово. Нет такого слова — пусто."""
    low = intent.spoken(ctx.session.message or "").replace("ё", "е")
    stems = {m.group(1)[:5] for m in PURPOSE_WORD_RE.finditer(low)} - MONTH_STEMS
    if not stems:
        return []
    return [d for d in docs if d.fields is not None and any(x in d.fields.purpose.lower().replace("ё", "е") for x in stems)]


async def _find(ctx: OpContext, args: OrderPdfInput) -> Hit | OpResult:
    """Какой документ печатать. Чужой для банка — всё равно что нет: адреса и номера чужих не раскрываются."""
    picked = ctx.session.resolved.get("document_id") or args.document_id
    number = re.sub(r"[^0-9]", "", args.number or "")
    try:
        if picked:
            return Hit(await ctx.gw.get_document(str(picked)))
        if number:
            docs = await ctx.gw.list_documents(number=number)
            if not docs:
                return _say(_t("not_found_number", number=number))
            return Hit(docs[0]) if len(docs) == 1 else _ask_document(ctx, docs, ctx.gw.last_event_id)
        if args.counterparty_query or ctx.session.resolved.get("counterparty_id"):
            return await _by_payee(ctx, args)
        newest = LAST_RE.search(intent.spoken(ctx.session.message or ""))
        if ctx.session.last_document_id and not args.period and not newest:
            return Hit(await ctx.gw.get_document(ctx.session.last_document_id))  # «распечатай её» — документ разговора
    except BankError as err:
        if err.code not in (BankErrorCode.NOT_FOUND, BankErrorCode.ACCESS_DENIED):
            raise
        return _say(_t("not_found"))
    a, b, _ = _period(ctx, args.period)
    docs, ev = await ctx.gw.tracked("list_documents", date_from=a, date_to=b, limit=50)
    docs = [d for d in docs if d.type in PRINTABLE and d.status not in DEAD]
    docs = _by_purpose(ctx, docs) or docs
    if docs and newest:
        docs = [max(docs, key=lambda d: d.created_at)]
    if not docs:
        return _say(_t("not_found"))
    if len(docs) == 1:
        return Hit(docs[0])
    plain = not args.period and not _by_purpose(ctx, docs)
    return _ask_document(ctx, docs, ev, "question_recent" if plain else "question")


async def get_payment_order_pdf(ctx: OpContext, args: OrderPdfInput) -> OpResult:
    hit = await _find(ctx, args)
    if isinstance(hit, OpResult):
        return hit
    doc, event = hit.doc, ctx.gw.last_event_id
    if doc.payee is not None:
        ctx.labeler.register_counterparty(doc.payee.name, doc.payee.unp, doc.payee.iban)
    ctx.facts.text(texts.label("doc_number"), doc.number, step=ctx.step_id, event=event)
    if doc.type == "payment_batch":
        return _say(_t("batch", doc_number=doc.number))
    if doc.type not in PRINTABLE or doc.amount is None or doc.payee is None:
        return _say(_t("not_payment", doc_number=doc.number, title=_kind(doc)))
    ctx.session.last_document_id = doc.id
    status = texts.t_or(f"doc_status.{doc.status.value}.label", doc.status.value)
    day, amount = doc.created_at.date(), format_money(doc.amount, doc.currency)
    result = OpResult(summary_key="answer", keep_template=True)
    result.fact_ids = [
        ctx.facts.money(texts.label("doc_amount"), doc.amount, doc.currency, step=ctx.step_id, event=event).id,
        ctx.facts.date(texts.label("doc_date"), day, step=ctx.step_id, event=event).id,
        ctx.facts.text(texts.label("doc_status"), status, step=ctx.step_id, event=event, raw=doc.status.value).id,
    ]
    if hit.note:
        result.assumptions.append(Assumption(kind="period", text=hit.note))
    result.summary_lines = [
        _t("summary", title=_kind(doc), doc_number=doc.number, date=format_date(day), counterparty=doc.payee.name,
           amount=amount, status=status)
    ]  # fmt: skip
    if doc.status in EDITABLE_STATUSES:
        result.summary_lines.append(_t("draft_note"))
    url = f"{WEB_PREFIX_BANK}/v1/documents/{doc.id}/order.pdf"
    file = ViewFile(file_label=_t("file_label"), file_url=url, file_name=f"payment-order-{doc.number}.pdf")
    result.view = ResponseView(files=[file], note_text=_t("note"))
    result.shown = [Shown("document", id=doc.id, title=_kind(doc), counterparty_id=doc.payee.id or None,
                          counterparty_name=doc.payee.name, amount=doc.amount, main=True)]  # fmt: skip
    result.brief = _t("brief", doc_number=doc.number)
    result.data_for_model = {
        "document_id": doc.id,
        "number": doc.number,
        "status": doc.status.value,
        "note": "Файл человек скачивает кнопкой под ответом; документ не изменился",
    }
    return result


# --- слова человека ---------------------------------------------------------------------------------------------------
# «распечатай», «на бумаге», «платёжку в PDF»: просят бумагу, а не платёж и не выписку
PAPER_RE = re.compile(
    r"(?<![а-я])(?:рас|на)?печата(?:й|ть|ем|ешь|йте|йка)\w*|(?<![а-я])р[ао]сп[еи]ч[ао]т\w*|раздрук\w*|надрук\w*|(?<![а-я])принт(?!ер)\w*|"
    r"на\s+бума[гж]\w*|на\s+папер\w*|(?<![а-я])бумажк[уиа](?![а-я])|бумажн\w+\s+(?:плат|поруч|копи|вариант)|"
    r"(?<![a-z])(?:raspechat|print(?!er))\w*"
)
PDF_RE = re.compile(r"(?<![a-z])pdf(?![a-z])|(?<![а-я])пдф")
FILE_RE = re.compile(r"(?<![а-я])файл\w*|(?<![а-я])копи[юяи](?![а-я])|(?<![а-я])скан(?:ом|у|а)?(?![а-я])")
ORDER_RE = re.compile(r"платежк\w*|плацежк\w*|платежн\w+\s+(?:поручени|документ)\w*|плацежн\w+\s+даручэнн\w*|(?<![а-я])п/?п(?![а-я])|platezhk\w*")
DOC_RE = re.compile(r"платеж\w*|плацеж\w*|перевод\w*|пераказ\w*|документ\w*|поручени\w*|даручэнн\w*|(?<![а-я])(?:ее|его)(?![а-я])")
# бумага, но не платёжка: у выписки, справки, реквизитов и счёта покупателю — свои операции
OTHER_RE = re.compile(r"(?<![а-я])за\s+(?:рас|на)?печат|(?<![а-я])принтер|паспорт|пашпарт|выписк|виписк|справк|даведк|реквизит|счет\w*|рахун\w*|отчет|(?<![a-z])(?:iso|pain)(?![a-z])|ведомост|таблиц|договор")
NUMBER_RE = re.compile(
    r"(?:№|(?<![a-z])no\.?|номер\w*|нумар\w*)\s*(\d{1,10})"
    r"|(?:платежк\w*|плацежк\w*|поручени\w*|даручэнн\w*|платеж\w*|плацеж\w*|документ\w*|platezh\w*|dokument\w*)"
    r"\s+(\d{1,10})(?![\d.,]*\s*(?:byn|руб|р\.|бел|за\s))"
)
# «заплати и распечатай», «подготовь платёжку и распечатай» — сначала дело, бумага потом: такую реплику разбирает модель
PAY_NOW_RE = re.compile(
    r"(?<![а-я])(?:за|о|пере|вы|до)?плати(?:те|м|ть)?(?![а-я])|(?<![а-я])(?:заплац|аплац|выплац)\w*"
    r"|(?<![а-я])(?:перевед|перечисл|перекин|перавядз|пералич)(?:и|ите|ь|ьте|ем)(?![а-я])|(?<![а-я])(?:перевести|перавесци)(?![а-я])"
    r"|(?<![а-я])(?:подготов|созда|состав|оформ|заполн|набер|падрыхт|ствар)\w*\s+(?:\S+\s+){0,2}?(?:плат|плац|поруч|даруч)"
)
LAST_RE = re.compile(r"(?<![а-я])(?:последн|апошн)\w*|(?<![a-z])posledn\w*")
PURPOSE_WORD_RE = re.compile(r"(?<![а-я])(?:за|по)\s+([а-я]{4,})")
MONTH_STEMS = frozenset(
    w[:5] for w in ("январь февраль март апрель июнь июль август сентябрь октябрь ноябрь декабрь месяц прошлый прошлую "
                    "квартал неделю сегодня вчера этот последний последние последнюю").split()
)  # fmt: skip
GIVE_RE = re.compile(
    r"(?<![а-я])(?:дай|скин|кинь|пришл|отправ|вышл|скача|выгруз|сохран|покаж|нуж(?:ен|на|но)|сдела|сформир|можно|хочу|"
    r"получить|распечат|пакаж|дашл|патрэбн|трэба)"
)
MONTH_RE = re.compile(
    r"(?<![а-я])(?:за|в|у)\s+(?:январ|феврал|март|апрел|ма[йея]|июн|июл|август|сентябр|октябр|ноябр|декабр|"
    r"студзен|лют|сакавик|красавик|трав|чэрвен|липен|жнивен|верас|кастрычник|листапад|снежан|прошл|этот|эту)"
)


NOT_NAME_RE = re.compile(
    r"(?:pdf|пдф|byn|ип|ооо|одо|чуп|унп|iban|январ|феврал|март|апрел|ма[йея]$|июн|июл|август|сентябр|октябр|ноябр|декабр|"
    r"студзен|лют|сакавик|красавик|трав|чэрв|липен|жнив|верас|кастрыч|листапад|лістапад|снеж|сьнеж|плат|плац|докум|поруч)"
)


def capitalized(text: str) -> list[str]:
    """Слова с большой буквы не в начале фразы — так пишут фамилии и названия."""
    from apps.agent.tools.wave2.stub_rules import names

    return [x for x in names(text) if not x.startswith("[")]


SPOKEN_PLACE_RE = re.compile(
    r"(?:№|номер\w*|нумар\w*|платежк\w*|плацежк\w*|поручени\w*|даручэнн\w*|документ\w*)\s+(?=[а-я])"
)


def _number(low: str) -> str:
    """Номер платёжки: цифрами или, при диктовке, словами — «номер пятьдесят восемь»."""
    m = NUMBER_RE.search(low)
    if m:
        return m.group(1) or m.group(2)
    for place in SPOKEN_PLACE_RE.finditer(low):
        said = money_words.find_amounts(low[place.end() :])
        if said and said[0].start == 0 and not said[0].money and said[0].value == int(said[0].value):
            return str(int(said[0].value))
    return ""


def asked(message: str) -> dict[str, str] | None:
    """Просят ли бумажную платёжку — и какую: номер из реплики. Просьба заплатить, выписка, справка — None."""
    low = intent.spoken(message or "").replace("ё", "е")
    if intent.is_latin_text(message or ""):
        low = f"{low} . {intent.spoken(to_cyrillic((message or '').lower())).replace('ё', 'е')}"  # «zaplati i raspechatay»
    if OTHER_RE.search(low) or PAY_NOW_RE.search(low):
        return None
    paper = bool(PAPER_RE.search(low)) and bool(DOC_RE.search(low) or ORDER_RE.search(low) or NUMBER_RE.search(low))
    file = bool(ORDER_RE.search(low) and (PDF_RE.search(low) or FILE_RE.search(low) and GIVE_RE.search(low)))
    if not paper and not file:
        return None
    number = _number(low)
    return {"number": number} if number else {}


async def route(run: Any) -> None:
    """Реплика целиком — просьба о бумажной платёжке: операцию вызывает код, модель в этом ходе не нужна, и ни один
    документ такой репликой не готовится. Просьб две («заплати и распечатай») — решает модель."""
    args = asked(run.message)
    if args is None or run.resume_call is not None or intent.several_asks(run.raw_message or run.message):
        return
    if not args:
        try:
            book = await payees.book(run)
        except BankError:
            return
        names = [m for m in payees.mentions(run.message, book) if payees.sure(run.message, m)]
        if names:
            args["counterparty_query"] = payees.said_of(run.message, names[0])
        else:
            said = [x for x in capitalized(run.raw_message or run.message) if not NOT_NAME_RE.match(x.lower())]
            if said:
                args["counterparty_query"] = said[0]  # назван тот, кого в справочнике нет: честный отказ, а не чужие строки
        if args or MONTH_RE.search(intent.spoken(run.message)):
            args["period"] = run.message[:60]
    run.resume_call = ToolCall(id=f"code_{run.turn}", name=NAME, arguments=args)
    run.allowed_drafts, run.code_only = set(), True


OPERATION = Operation(
    name=NAME,
    catalog_no=52,
    risk=RiskClass.READ,
    input_model=OrderPdfInput,
    handler=get_payment_order_pdf,
    description_for_model=(
        "Платёжное поручение (платёжка) на бумаге, в PDF: по номеру, по получателю и периоду. Документ не меняется; "
        "файл человек скачивает кнопкой под ответом. Вызывай на «распечатай платёжку № 58», «дай платёжку поставщику "
        "за ноябрь в PDF»."
    ),
    section="payments",
    wave=2,
    example="Распечатай платёжку № 58",
)

__all__ = ["OPERATION", "OrderPdfInput", "asked", "get_payment_order_pdf", "route"]
