"""Разговор как у живого человека: что код понимает по сказанному и показанному раньше (docs/19, раздел «Что починить
сразу»). Оркестратор зовёт эти функции до модели; ответ или вызов операции делает код — модель в них не участвует.

1. Вопрос о только что подготовленном документе («почему 229,20», «откуда комиссия», «что ты сделал»,
   «я просил 228,50») — ответ из полей документа; расхождение с просьбой называется прямо и предлагается исправить.
2. Двоякие слова («какие карты доступны» — свои или новые) — один вопрос с двумя вариантами.
3. «Самая большая трата» — одна операция, а не получатель с наибольшей суммой.
4. Названное и показанное («дорогу», «вторую», «этим ребятам») берётся кодом; рекомендация в выборе не участвует.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from apps.agent import texts
from apps.agent.core import intent, products, references, takeback
from apps.agent.llm.base import ToolCall
from apps.agent.tools.context import Clarification, Shown
from apps.agent.tools.cost import fee_of
from apps.agent.tools.money.common import short_title
from apps.common.agent_response import Assumption, Option
from apps.common.bank import EDITABLE_STATUSES, BankError, Document
from apps.common.money import format_amount, format_money, q
from apps.common.operations import RiskClass

if TYPE_CHECKING:
    from apps.agent.core.orchestrator import Orchestrator, Run

S = references.spoken


# ---------------------------------------------------------------------------------------------------------------------
# 1. вопрос о только что подготовленном документе
# ---------------------------------------------------------------------------------------------------------------------
_WHY = r"(?:почему|откуда|с\s+чего|зачем|за\s+что|отчего|чего\s+это|чаму|адкуль)"
WHY_MONEY_RE = re.compile(
    r"(?<![а-я])" + _WHY + r"(?![а-я])(?:.{0,40}?(?:столько|сумм|комисси|спис|спиш|больше|меньше|больш|лишн|так\s+мало|"
    r"так\s+много|разниц|взял|взялась|взялись|бер[её]т|\d)|\s*\??$)"
)
FEE_RE = re.compile(r"(?<![а-я])(?:комисси\w*|камiси\w*|камиси\w*)(?![а-я])")
WHAT_DONE_RE = re.compile(
    r"(?<![а-я])(?:что|чего|што)\s+(?:именно\s+|конкретно\s+)?(?:мне\s+|я\s+|надо\s+|нужно\s+){0,2}(?:подписыва(?:ть|ю)|подписать)(?![а-я])|"
    r"(?<![а-я])(?:что|чего|што|че|чё)\s+(?:ты|вы)\s+(?:(?:мне|там|тут|сейчас|уже|только|именно)\s+){0,3}(?:сделал|"
    r"подготовил|создал|оформил|"
    r"натворил|сформировал|зробил|зрабил|наделал)\w*|(?:что|че)\s+(?:там\s+)?(?:получилось|вышло|"
    r"подготовлено|в\s+итоге)"
    r"(?![а-я])|(?:ты|вы)\s+(?:что|чего|че)\s+(?:сделал|подготовил|создал|натворил)\w*|что\s+это\s+(?:за\s+(?:документ|"
    r"плат[её]ж|платежка|заявка|сумма|черновик)|такое|было)"
)
WHAT_SUM_RE = re.compile(
    r"(?<![а-я])(?:что|шо)\s+за\s+(?:\d|сумм|комисси|списани|цифр|числ|разниц|деньг|\+)"
    r"|(?:сколько|скольки)\s+(?:в\s+итоге\s+)?(?:спишется|спишут|списывается|спишешь|уйдет|снимут|"
    r"снимется|всего\s+спиш)"
    r"|(?:итого|всего)\s+сколько|из\s+чего\s+(?:сложил|состоит|складыва)"
)
FIELD_RE = re.compile(
    r"(?<![а-я])(?:какое\s+(?:там\s+|у\s+него\s+)?назначени\w*|за\s+что\s+(?:этот\s+)?плат[её]ж|"
    r"кому\s+(?:это|он|этот\s+плат|"
    r"уйд[её]т|плат[её]ж|платим|ты\s+(?:это\s+)?(?:подготовил|отправ))|с\s+какого\s+(?:сч[её]та|"
    r"счета)|куда\s+(?:это|уйдут|уйд[её]т)|"
    r"на\s+какой\s+сч[её]т)"
)
CLAIM_RE = re.compile(
    r"(?<![а-я])(?:я\s+(?:же|ж|ведь|тебе|вам|там)?\s*(?:же\s+|ж\s+|ведь\s+)?(?:прос\w+|говор\w+|"
    r"сказал\w*|писал\w*|написал\w*|"
    r"хотел\w*|имел\w*\s+в\s+виду|назвал\w*|велел\w*|казал\w*)|должно\s+быть|надо\s+было|нужно\s+было|"
    r"если\s+я\s+прос\w+|просил\w*\s+же|сказал\w*\s+же|говорил\w*\s+же|прасил\w*|прасиу)"
)
WRONG_RE = re.compile(
    r"(?<![а-я])(?:не\s+та\s+(?:сумма|карта|цифра)|не\s+ту\s+(?:сумму|карту)|не\s+такая\s+сумма|сумма\s+не\s+та|"
    r"неправильн\w+\s+(?:сумм|карт|платеж)|неверн\w+\s+(?:сумм|карт)|ошиб\w*\s+(?:в|с)\s+сумм|"
    r"не\s+тот\s+(?:пакет|получатель)|"
    r"карта\s+не\s+та|ты\s+ошиб\w*|вы\s+ошиб\w*|это\s+не\s+(?:то|та|тот)\b)"
)
# о другом деле: прошлые списания, отказ банка, расходы — на это отвечают операции
OTHER_TOPIC_RE = re.compile(
    r"отклон|вернул|(?<![а-я])не\s+прош|вчера|позавчера|прошл|за\s+(?:октябр|ноябр|сентябр|месяц|недел|квартал|год)|расход|трат|"
    r"поступлен|пришл|эквайр|курс|выписк|зарплат|списал[иа]|блокир|тариф|овердрафт|справк"
)
YES_RE = re.compile(
    r"^(?:ну\s+)?(?:да|ага|угу|так|ок|окей|конечно|давай(?:те)?|исправ\w*|поменяй\w*|верно|точно|правильно|йес|yes|"
    r"можно|хорошо|пожалуйста|будь\s+добр\w*|исправляй\w*|зрабi|выправ\w*|так\s+так)(?![а-я])"
)
NO_RE = re.compile(
    r"^(?:ну\s+)?(?:нет|не|оставь\w*|пусть\s+так|не\s+надо|не\s+нужно|ничего|норм|так\s+оставь)(?![а-я])"
)


def about_document(text: str, *, fresh: bool) -> str | None:
    """О чём вопрос про подготовленный документ: "sum" — сумма и комиссия, "what" — что сделано, "claim" — «я просил
    другое», "field" — назначение, получатель, счёт. None — вопрос не о нём. `fresh` — документ готов прошлым ходом."""
    low = S(text).strip()
    if not low or re.search(r"(?:№|no|номер)\s*\d", low):
        return None
    if WHAT_DONE_RE.search(low) and not intent.user_amounts(text):
        return "what"  # «а что ты подготовил? я же просил не заявку» — сначала сказать, что подготовлено
    if CLAIM_RE.search(low) and (intent.user_amounts(text) or "?" in text or fresh):
        return "claim"
    if WRONG_RE.search(low):
        return "claim"
    about = " ".join(
        s for s in re.split(r"(?<!\d)[.!?…\n]+(?!\d)", low) if re.search(r"комисс|спис|спиш|сумм|\d|почему|откуда|чаму|адкуль", s)
    )
    if OTHER_TOPIC_RE.search(about if WHY_MONEY_RE.search(about) or FEE_RE.search(about) else low):
        return None
    if WHY_MONEY_RE.search(low) or WHAT_SUM_RE.search(low):
        return "sum"
    if FEE_RE.search(low) and (re.search(_WHY, low) or "?" in text or re.search(r"что\s+за|какая|сколько", low)):
        return "sum"
    if WHAT_DONE_RE.search(low):
        return "what"
    if fresh and FIELD_RE.search(low):
        return "field"
    if fresh and re.fullmatch(r"(?:а\s+)?(?:почему|зачем|откуда|что\s+это)\s*\??", low):
        return "sum"
    return None


def asks_what(text: str) -> bool:
    """«Стоп, а что ты подготовил?» — вопрос о сделанном, каким бы ни было начало реплики."""
    low = S(text)
    return bool(WHAT_DONE_RE.search(low)) and not intent.user_amounts(text)


@dataclass
class _DocView:
    doc: Document
    amount: Decimal | None
    fee: Decimal
    total: Decimal | None


ALL_MONEY_RE = re.compile(r"(?<![а-я])(?:все|усе)\s+(?:\S+\s+)?(?:деньги|средства|бабки|грошы)(?![а-я])|весь\s+(?:\S+\s+)?(?:остаток|баланс)")


async def explain_document(orch: Orchestrator, run: Run) -> bool:
    """Ответ на вопрос о документе, подготовленном в этом разговоре. True — ответ готов, модель не нужна."""
    ask = run.session.last_ask
    if ask is None or run.request.option_id:
        return False
    distance = run.turn - ask.turn
    if distance < 1 or distance > 4:
        return False
    if "cancel_document" in run.allowed_drafts and intent.CANCEL_RE.search(S(run.message)):
        return False  # «этот платёж не надо, отмените его… и что это за налог»: просят отменить
    kind = about_document(run.message, fresh=distance == 1)
    if kind is None:
        return False
    if (
        kind != "claim"
        and (run.allowed_drafts - {"cancel_document"})
        and not intent.QUESTION_WORD_RE.search(S(run.message))
    ):
        return False  # «заплати … почему-то» — новое дело, а не вопрос
    try:
        doc = await run.gw.get_document(ask.document_id)
    except BankError:
        return False
    ev = run.gw.last_event_id
    view = _DocView(doc, doc.amount, doc.fee or Decimal("0"), doc.total_debit)
    if kind == "claim" and ALL_MONEY_RE.search(S(run.message)) and not intent.user_amounts(run.message):
        kind = "sum"  # «я же сказал ВСЕ деньги»: сумма документа и есть весь остаток — её и объясняем
    claim = _claim(run, ask, kind)
    product = await _claimed_product(run, doc) if kind == "claim" else None
    if kind == "claim" and claim is None and product is None:
        return False  # «я просил не это» без того, что именно: разберёт модель или поправка документа
    if await _pays_another(run, doc):
        return False  # «ошибка вышла, говорю вам точно: отправьте ту же сумму Ковалёву» — новый платёж, а не вопрос о прежнем
    run.log.emit(
        "verification", "system", document_id=doc.id,
        result_brief=f"вопрос о подготовленном документе ({kind}): ответ из его полей",
    )  # fmt: skip
    _facts(run, view, ev)
    lines: list[str] = []
    if product is not None:
        wanted, was = product
        if wanted.id == str(doc.details.get("product_id") or doc.details.get("plan_id") or ""):
            lines.append(texts.t("about_doc.same_product", product=short_title(wanted.title)))
            return _answer(run, lines, doc)
        run.clarification = Clarification(
            topic="fix",
            question=texts.t("about_doc.mismatch_product", wanted=short_title(wanted.title), was=short_title(was)),
            reason=texts.t("about_doc.mismatch_why"),
            options=[
                Option(id="fix", label=texts.t("about_doc.fix_product", product=short_title(wanted.title)),
                       payload={"action": "fix", "product": wanted.id}),
                Option(id="keep", label=texts.t("about_doc.keep_product", product=short_title(was)),
                       payload={"action": "keep"}),
            ],
            operation=ask.operation,
        )  # fmt: skip
        return True
    if claim is not None and doc.type == "fx_order" and claim in _fx_sides(doc):
        claim = None  # названа одна из сторон сделки: «купи 150 евро» — 150,00 EUR за 523,50 BYN, ошибки нет
    if claim is not None and view.amount is not None and claim != view.amount and doc.status in EDITABLE_STATUSES:
        run.facts.money(texts.label("amount"), claim, doc.currency, step=None, event=None, source="user")
        asked_total = view.total is not None and claim == view.total
        if not asked_total:
            head = ""
            if view.fee > 0 and view.total is not None and view.total in intent.user_amounts(run.message):
                head = _breakdown(view) + " "
            run.clarification = Clarification(
                topic="fix",
                question=head + texts.t("about_doc.mismatch", asked=format_money(claim, doc.currency),
                                        amount=format_money(view.amount, doc.currency)),
                reason=texts.t("about_doc.mismatch_why"),
                options=[
                    Option(id="fix", label=texts.t("about_doc.fix", amount=format_money(claim, doc.currency)),
                           payload={"action": "fix", "amount": f"{claim:.2f}"}),
                    Option(id="keep", label=texts.t("about_doc.keep", amount=format_money(view.amount, doc.currency)),
                           payload={"action": "keep"}),
                ],
                operation=ask.operation,
            )  # fmt: skip
            return True
    if kind == "what":
        lines.append(_what(run, doc, ask.summary))
        if view.fee > 0:
            lines.append(_breakdown(view))
        lines.append(_state(doc))
    elif kind == "field":
        lines += _fields(doc)
        if view.fee > 0:
            lines.append(_breakdown(view))
    else:
        if _sum_is_yours(run, ask, view):
            # «а почему 250?»: сумму назвал сам человек — это и есть ответ, комиссия — второй строкой
            lines.append(texts.t("about_doc.sum_is_yours", amount=format_money(view.amount or Decimal("0"), doc.currency)))
        if view.amount is None:
            lines += [_what(run, doc, ask.summary), _state(doc)]
        elif view.fee > 0:
            lines += [_breakdown(view), await _fee_reason(run, doc, view)]
        elif doc.type == "payment_order" and fee_of(doc) == (None, None):
            lines.append(texts.t("about_doc.fee_unknown", amount=format_money(view.amount, doc.currency)))
        else:
            lines.append(texts.t("about_doc.no_fee", total=format_money(view.total or view.amount, doc.currency)))
    return _answer(run, [x for x in lines if x], doc)


def _sum_is_yours(run: Run, ask: Any, view: _DocView) -> bool:
    """Спрашивают о самой сумме документа («а почему 250?»), и её назвал человек в просьбе или в ответе на вопрос."""
    asked = [a for a in intent.user_amounts(run.message) if a > 0]
    said = {a for text in ask.said for a in intent.user_amounts(text)}
    return bool(asked) and view.amount is not None and all(a == view.amount for a in asked) and view.amount in said


async def _pays_another(run: Run, doc: Document) -> bool:
    """В реплике — просьба заплатить, и получатель в ней другой, чем в подготовленном документе."""
    from apps.agent.core import payees, takeback, wishes

    if not any(wishes.pay_clause(c) for c in wishes.clauses(run.message)):
        return False
    try:
        book = await payees.book(run)
    except BankError:
        return False
    sure = [m for m in payees.mentions(run.message, book) if payees.sure(run.message, m)]
    mine = doc.fields.counterparty_id if doc.fields is not None else (doc.payee.id if doc.payee is not None else None)
    return any(c.id != mine for c in payees.distinct(takeback.names(run.message, sure, book)))


def _answer(run: Run, lines: list[str], doc: Document) -> bool:
    run.summary_lines = lines
    run.summary_key = "answer"
    run.keep_template = True
    run.session.last_document_id = doc.id
    return True


def _facts(run: Run, view: _DocView, ev: str | None) -> None:
    doc = view.doc
    run.facts.text(texts.label("doc_number"), doc.number, step=None, event=ev)
    if view.amount is not None:
        run.facts.money(texts.label("amount"), view.amount, doc.currency, step=None, event=ev)
    if view.fee > 0:
        run.facts.money(texts.label("fee"), view.fee, doc.currency, step=None, event=ev)
    if view.total is not None:
        run.facts.money(texts.label("total"), view.total, doc.currency, step=None, event=ev)
    if doc.payee is not None:
        run.session.labeler.register_counterparty(doc.payee.name, doc.payee.unp, doc.payee.iban)
        run.facts.text(texts.label("payee"), doc.payee.name, step=None, event=ev)


def _breakdown(view: _DocView) -> str:
    doc = view.doc
    total = view.total if view.total is not None else q((view.amount or Decimal("0")) + view.fee)
    return texts.t("about_doc.breakdown", amount=format_amount(view.amount or Decimal("0")),
                   fee=format_amount(view.fee), total=format_money(total, doc.currency))  # fmt: skip


async def _fee_reason(run: Run, doc: Document, view: _DocView) -> str:
    """Откуда комиссия — словами тарифа банка."""
    try:
        tariffs, ev = await run.gw.tracked("get_tariffs")
    except BankError:
        return texts.t("about_doc.fee_plain")
    same = [t for t in tariffs if t.fixed == view.fee and not t.percent]
    urgent = bool(doc.fields and doc.fields.urgent)
    want = ("PAY_URGENT",) if urgent else ("PAY_OTHER_BANK", "PAY_SAME_BANK", "PERSONAL_INCOME")
    best = next((t for t in same if t.code in want), same[0] if same else None)
    if best is None:
        best = next((t for t in tariffs if t.code == "PERSONAL_INCOME" and doc.type == "own_transfer"), None)
    if best is None:
        return texts.t("about_doc.fee_plain")
    run.facts.text(texts.label("tariff"), best.title, step=None, event=ev)
    return texts.t("about_doc.fee_reason", tariff=best.title)


def _what(run: Run, doc: Document, summary: str) -> str:
    kind = texts.t_or(f"doc_kinds.{doc.type}", texts.t("doc_kinds.other"))
    if doc.title and any("а" <= ch <= "я" for ch in doc.title.lower()):
        kind = doc.title
    parts = []
    if doc.payee is not None:
        parts.append(doc.payee.name)
    if doc.amount is not None:
        parts.append(format_money(doc.amount, doc.currency))
    purpose = (doc.fields.purpose if doc.fields else "") or ""
    product = doc.details.get("product_title") or doc.details.get("plan_title")
    if product:
        parts.append(str(product))
    if not parts and summary:
        return f"№ {doc.number}: {summary.splitlines()[0]}"
    what = ", ".join(parts)
    key = "about_doc.what_purpose" if purpose else "about_doc.what"
    return texts.t(key, kind=kind, number=doc.number, what=what, purpose=purpose)


def _fields(doc: Document) -> list[str]:
    out = []
    purpose = (doc.fields.purpose if doc.fields else "") or ""
    payee = doc.payee.name if doc.payee is not None else ""
    account = (getattr(doc.payer, "account_title", "") or "") if doc.payer is not None else ""
    if payee:
        amount = format_money(doc.amount, doc.currency) if doc.amount is not None else ""
        out.append(texts.t("about_doc.payee_line", payee=payee, amount=amount))
    if purpose:
        out.append(texts.t("about_doc.purpose_line", purpose=purpose))
    if account:
        out.append(texts.t("about_doc.account_line", account=account))
    return out or [texts.t("about_doc.see_card", number=doc.number)]


def _state(doc: Document) -> str:
    return texts.t_or(f"about_doc.state_{doc.status.value}", texts.t("about_doc.state_other"))


def _claim(run: Run, ask: Any, kind: str) -> Decimal | None:
    """Сумма, которую человек считает верной: названная в этой реплике («я просил 228 и ещё пол») или в его просьбе."""
    text, _ = intent.normalize_money(run.raw_message or run.message, about_money=True)
    said = [a for a in intent.user_amounts(text) if a > 0]
    m = CLAIM_RE.search(S(text))
    if m is not None:
        after = [a for a in intent.user_amounts(text[m.end() :]) if a > 0]
        if len(after) == 1:
            return after[0]
    if kind == "claim" and len(said) == 1:
        return said[0]
    asked: list[Decimal] = []
    for phrase in ask.said:
        clean, _ = intent.normalize_money(phrase, about_money=True)
        asked += [a for a in intent.user_amounts(clean) if a > 0]
    asked = list(dict.fromkeys(asked))
    # в просьбе одна сумма — по ней и сверяем: расхождение помощник называет сам
    return asked[0] if len(asked) == 1 else None


async def _claimed_product(run: Run, doc: Document) -> tuple[Shown, str] | None:
    """«Я просил дорогу»: какую карту или пакет назвал человек и что в документе."""
    product_id = doc.details.get("product_id")
    plan_id = doc.details.get("plan_id")
    if not product_id and not plan_id:
        return None
    try:
        if product_id:
            items = [Shown("card_product", id=p.id, title=p.title) for p in await run.gw.list_card_products()]
        else:
            items = [Shown("plan", id=p.id, title=p.title) for p in await run.gw.list_tariff_plans()]
    except BankError:
        return None
    was = next((i.title for i in items if i.id == (product_id or plan_id)), "")
    named = references.named_in(run.message, [(i.id, i.title) for i in items])
    if len(named) != 1:
        return None
    wanted = next(i for i in items if i.id == named[0])
    return wanted, was


def _loan_mode(low: str) -> str | None:
    """«лучше сократить срок, платёж и так не хочу менять» — срок; «пусть платёж станет меньше» — платёж."""
    keep_payment = bool(re.search(r"плат[её]ж\w*\s+(?:\S+\s+){0,5}?(?:не\s+(?:хочу|надо|нужно)?\s*(?:менять|трогать|меня)|прежн|остан|остав|та(?:кой|ким)\s+же|тот\s+же)", low))
    keep_term = bool(re.search(r"срок\w*\s+(?:\S+\s+){0,5}?(?:не\s+(?:хочу|надо|нужно)?\s*(?:менять|трогать|меня)|прежн|остан|остав|тот\s+же)", low))
    term = bool(expected_terms().LOAN_TERM_RE.search(low) or re.search(r"сакрач\w*\s+(?:\S+\s+){0,2}?(?:срок|тэрмин)", low)) and not keep_term
    pay = bool(expected_terms().LOAN_PAYMENT_RE.search(low)) and not keep_payment
    if term and not pay or (keep_payment and not pay):
        return "reduce_term"
    if pay and not term or (keep_term and not term):
        return "reduce_payment"
    return None


def expected_terms() -> Any:
    from apps.agent.core import expected

    return expected


# «выбирайте „напишу сам“», «вариант „напишу сам“», «не он», «не они»
OWN_WORDS_RE = re.compile(r"напишу\s+сам|напишу\s+сама|(?<![а-я])не\s+(?:он|она|они|это|то|туда|тот|та|те)(?![а-я])|(?<![а-я])ошиб\w*")


def _payee_answer(text: str, options: list[Option]) -> str | None:
    """Кого из предложенных получателей человек назвал в ответе: по УНП или точному имени (в падеже, транслитом)."""
    from apps.agent.core import payees

    rows = [(o, re.search(r"\d{9}", o.label)) for o in options if o.payload.get("counterparty_id")]
    said = set(re.findall(r"(?<!\d)\d{9}(?!\d)", text))
    by_unp = [o.id for o, u in rows if u and u.group(0) in said]
    if len(by_unp) == 1:
        return by_unp[0]
    if not rows or re.search(r"(?<![а-яё])(?:ни\s+тот|никому|отмен|не\s+надо|другой|другому|иной)", S(text)):
        return None
    if len(rows) == 1 and (NO_RE.match(S(text).strip()) or OWN_WORDS_RE.search(S(text))):
        return None  # «Нет, на „Офис-Мастер“ я не работаю… выбирайте „Напишу сам“»: единственный вариант отвергнут
    book = [payees.Named(o.id, o.label.split(", УНП")[0].strip()) for o, _ in rows]
    cps = payees.distinct(takeback.names(text, payees.mentions(text, book)))
    if not cps and len(rows) == 1 and YES_RE.match(S(text).strip()) and len(text.split()) <= 6:
        return rows[0][0].id  # «„Лакраска“ — это ООО „ЛакКраска“?» — «да», «ага, она»
    return cps[0].id if len(cps) == 1 else None


AS_LAST_TIME_RE = re.compile(
    r"(?<![а-яё])(?:как\s+(?:и\s+)?(?:в\s+)?(?:прошл\w*|тот\s+раз|раньше|обычно|всегда)|(?:столько|стольки)\s+же|(?:та|ту|такую|такая)\s+же"
    r"(?:\s+сумм\w+)?|так\s+же|сколько\s+(?:и\s+)?(?:в\s+)?прошл\w*|як\s+(?:и\s+)?(?:у\s+)?(?:минул\w*|раней|звычайна|зауседы))(?![а-яё])"
)


def match_answer(text: str, pending: Any) -> str | None:
    """Ответ человека своими словами на вопрос с вариантами — какой это вариант: «второй», «тому что пром», «новые»,
    «да, исправь». Не похоже на вариант — None."""
    options = [o for o in pending.options if o.payload.get("action") not in ("write", "other")]
    if not options:
        return None
    text = takeback.last_said(text)  # «с зарплаты работников, ой нет, налог ип»: ответ — сказанное последним
    modes = {o.payload.get("mode"): o.id for o in options if o.payload.get("mode")}
    if {"reduce_term", "reduce_payment"} <= set(modes):
        chosen = _loan_mode(S(text))
        if chosen is not None:
            return modes[chosen]
    if pending.topic == "counterparty":
        # ответ может быть длинным и транслитом: «ne tem, chto s pohozhim nazvaniem, а „stroydrev“», «ооо „стройдрев“, 993000036»
        chosen = _payee_answer(text, options)
        if chosen is not None:
            return chosen
    low = S(text).strip()
    said, _ = intent.normalize_money(text, about_money=True)
    amounts = [a for a in intent.user_amounts(said) if a > 0]
    if pending.topic == "fix":
        if len(amounts) == 1 and not intent.PAY_RE.search(low) and "amount" in options[0].payload:
            options[0].payload["amount"] = f"{amounts[0]:.2f}"  # «нет, 230» — назвал сумму сам
            return options[0].id
        if NO_RE.match(low):
            return next((o.id for o in options if o.payload.get("action") == "keep"), None)
        if YES_RE.match(low):
            return options[0].id
        return None
    if pending.topic == "ambiguous":
        # «новые, конечно! свои уже есть», «не мои, а новые»: названное первым и не отвергнутое
        spots = [
            (m.start(), o.id)
            for o in options
            if (m := re.search(r"(?<!не )(?<!без )(?:" + str(o.payload.get("match") or "$^") + ")", low)) is not None
        ]
        spots.sort()
        return spots[0][1] if len(spots) == 1 or (spots and spots[0][0] <= 12) else None
    if len(low.split()) > 8 or "?" in text:
        return None
    if pending.topic == "amount" and amounts:
        same = [o.id for o in options if o.payload.get("amount") == f"{amounts[0]:.2f}" and len(amounts) == 1]
        return same[0] if len(same) == 1 and not intent.text_without_amounts(said) else None
    if pending.topic == "amount" and YES_RE.match(low):
        # «на 20 000 «Старт» не оформить. Подходит «Оборот» — оформить его?» → «да»: единственное предложение взамен
        offered = [o.id for o in options if o.payload.get("offer")]
        if len(offered) == 1:
            return offered[0]
    if pending.topic == "amount" and NO_RE.match(low):
        # «…подходит «Оборот» — оформить его?» → «нет»: кнопка «Не нужно», а не «Не понял ответ»
        refused = [o.id for o in options if o.payload.get("action") == "cancel"]
        if len(refused) == 1:
            return refused[0]
    if pending.topic == "amount":
        # деньги по созвучию слов не выбираем («какие счета…» — не «как в прошлый раз»): только прямо сказанное
        priced = [o.id for o in options if o.payload.get("amount")]
        return priced[0] if len(priced) == 1 and AS_LAST_TIME_RE.search(low) and not intent.NEW_REQUEST_RE.match(low) else None
    if pending.topic in ("purpose",):
        return None  # назначение — свободный текст, его не подгоняем под вариант
    if pending.topic == "reference" and (number := re.fullmatch(r"(?:(?:№|no|номер|документ\w*|плат[её]ж\w*)\s*)*(\d{2,})[\s.!]*", low)):
        same = [o.id for o in options if re.search(rf"№\s*{number.group(1)}(?!\d)", o.label)]
        return same[0] if len(same) == 1 else None  # номер из цифр — только целиком: похожий — не он
    got = references.ordinal(text)
    if got is not None and len(low.split()) <= 4 and -len(options) <= got[0] < len(options):
        return options[got[0]].id
    by_unp = [o.id for o in options if (u := re.search(r"\d{9}", o.label)) and u.group(0) in text]
    if len(by_unp) == 1:
        return by_unp[0]
    if amounts and pending.topic not in ("counterparty", "reference", "other", "account"):
        return None
    if intent.new_request(text, free_topic=True):
        return None  # «какие счета надо оплатить» — новый вопрос, а не вариант, похожий на него словом
    # слово просьбы и валюта вариант не выбирают: «заплати лапа-фарм 100 BYN» — не налог «с зарплаты… 342,00 BYN»
    words = re.sub(r"(?<![а-яa-z])(?:byn|руб\w*|бел\w*\s+руб\w*|р\.)(?![а-яa-z])", " ", intent.PAY_RE.sub(" ", low))
    named = references.named_in(words, [(o.id, o.label) for o in options])
    return named[0] if len(named) == 1 else None


# ---------------------------------------------------------------------------------------------------------------------
# 2. двоякие слова
# ---------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Ambiguity:
    key: str
    ask: re.Pattern[str]  # о чём речь
    own: re.Pattern[str]  # сказано «мои» — не двояко
    other: re.Pattern[str]  # сказано «новые», «оформить» — не двояко
    options: tuple[tuple[str, str, dict[str, Any], str], ...]  # (ключ текста, операция, аргументы, слова ответа)


_OWN = (
    r"(?<![а-я])(?:у\s+меня|мо[ийеяюих]+|мою|моей|своих?|привязан\w*|лимит\w*|номер\w*|заблок\w*|"
    r"статус\w*|открыт[аоы]?)(?![а-я])"
)
_NEW = (
    r"(?<![а-я])(?:нов\w+|оформ\w*|подключ\w*|заказ\w*|выпуст\w*|открыть|открыт[ьи]|предлага\w*|"
    r"у\s+вас|в\s+банке|банка|"
    r"каталог\w*|выгодн\w*|кэшб\w*|кешб\w*|возврат\w*|бывают|бывает|получить|взять|завести|новых|возьму|сравн\w*|лучше|"
    r"лучшая|подобр\w*|подбер\w*|можно|могу)(?![а-я])"
)
_LOOK = (
    r"(?:какие|какая|каки[ея]|што\s+за|что\s+за|доступн\w*|есть|имеются|вариант\w*|посмотр\w*|"
    r"глян\w*|показ\w*|список|перечень)"
)
# «что по кредитам», «как там с кредитом», «што па крэдытах»
_CREDIT_NEWS = (
    r"(?<![а-я])(?:что|чего|че|чо|шо|што|як|как|какие\s+новости)\s+(?:(?:там|тут|сейчас|вообще|у\s+меня|у\s+нас|с\s+моим\w*|мой|моим|моему|моими|нашим\w*|па|по|с|со|насчет|за)\s+)*"
    r"(?:кредит(?!ор|ов?к)\w*|крэды[тц]\w*)"
)
AMBIGUITIES: tuple[Ambiguity, ...] = (
    Ambiguity(
        key="cards",
        ask=re.compile(
            r"(?:какие|какая|што\s+за|что\s+за)\s+(?:есть\s+|тут\s+|там\s+)?карт\w*(?:\s+(?:доступн\w*|есть|"
            r"имеются|можно\s+посмотр\w*|"
            r"вообще|тут|там|сейчас|для\s+\S+))*\s*\??$|карт\w*\s+(?:сейчас\s+|вообще\s+|тут\s+)*(?:доступн\w*|имеются)|доступн\w*\s+карт\w*|"
            r"(?:посмотр\w*|глян\w*|показ\w*|покаж\w*)\s+(?:какие\s+|доступн\w*\s+)+карт\w*"
        ),
        own=re.compile(_OWN),
        other=re.compile(_NEW),
        options=(
            ("own", "list_cards", {}, r"мо[ийеяю]|сво[ийею]|действующ|текущ|что\s+есть|имеющ|перв|старые|уже"),
            ("new", "compare_cards", {}, r"нов|подключ|оформ|заказ|каталог|банк|друг|втор|можно"),
        ),
    ),
    Ambiguity(
        key="credits",
        ask=re.compile(
            r"(?:какие|какой)\s+(?:есть\s+)?кредит\w*(?:\s+(?:доступн\w*|есть|имеются))*\s*\??$|доступн\w*\s+кредит\w*|"
            r"кредит\w*\s+доступн\w*|" + _CREDIT_NEWS + r"[\s?.!]*$"
        ),
        own=re.compile(_OWN),
        other=re.compile(_NEW + r"|овердрафт"),
        options=(
            ("own", "get_loan_info", {}, r"мо[ийеяю]|сво[ийею]|действующ|текущ|что\s+есть|перв|уже"),
            (
                "new",
                "create_credit_request",
                {"kind": "credit", "submit": False},
                r"нов|оформ|взять|получ|втор|банк|предлож",
            ),
        ),
    ),
)


def ambiguous_topic(text: str) -> Ambiguity | None:
    """Вопрос, который можно понять двояко: «какие карты доступны» — свои или новые. Сказано «мои» или «новые» —
    не двояко."""
    low = S(text).strip()
    for part in re.split(r"[.!?;]+", low):
        part = part.strip(" ,")
        if not part or len(part) > 110:
            continue
        for a in AMBIGUITIES:
            if a.ask.search(part) and not a.own.search(low) and not a.other.search(part):
                return a
    return None


OWN_CREDIT_RE = re.compile(r"^(?:а\s+|ну\s+|и\s+|слушай\s+)*" + _CREDIT_NEWS + r"[\s?.!]*$")


def own_credit(text: str) -> bool:
    """«что у меня по кредитам», «что по моему кредиту» — свой кредит, спрашивать не о чем."""
    low = S(text).strip()
    return bool(OWN_CREDIT_RE.match(low)) and re.search(r"(?<![а-я])(?:у\s+меня|у\s+нас|мо(?:й|им\w*|ему|ем)|наш\w*)(?![а-я])", low) is not None


def ask_ambiguous(run: Run, a: Ambiguity) -> None:
    run.clarification = Clarification(
        topic="ambiguous",
        question=texts.t(f"clarify.ambiguous.{a.key}.question"),
        reason=texts.t("clarify.ambiguous.why"),
        options=[
            Option(id=f"o{i}", label=texts.t(f"clarify.ambiguous.{a.key}.{name}"),
                   payload={"action": "call", "operation": op, "args": dict(args), "match": words})
            for i, (name, op, args, words) in enumerate(a.options, start=1)
        ],
        operation="",
    )  # fmt: skip


# «нет, новые к подключению» после своих карт — та же двоякость, понятая не так
SWITCHES: tuple[tuple[str, re.Pattern[str], str, dict[str, Any]], ...] = (
    (
        "list_cards",
        re.compile(
            r"^(?:нет|не|а|не\s+те|не\s+эти)?[,\s]*(?:я\s+про\s+|мне\s+|покажи\s+|дай\s+)?(?:нов\w+|другие|"
            r"котор\w+\s+можно|"
            r"доступн\w+|к\s+подключ\w*|что\s+можно\s+(?:оформ|подключ|взять)\w*|для\s+(?:оформ|подключ)\w*)"
        ),
        "compare_cards",
        {},
    ),
    (
        "compare_cards",
        re.compile(
            r"^(?:нет|не|а|не\s+те)?[,\s]*(?:я\s+про\s+|мне\s+|покажи\s+|дай\s+)?(?:мои|свои|"
            r"те\s+что\s+(?:у\s+меня\s+)?есть|уже)"
        ),
        "list_cards",
        {},
    ),
)


def _fx_sides(doc: Document) -> set[Decimal]:
    """Обе стороны заявки на валюту — сколько уходит и сколько приходит."""
    out: set[Decimal] = set()
    for value in [doc.amount, *(doc.details or {}).values()]:
        try:
            out.add(q(Decimal(str(value))))
        except (ArithmeticError, ValueError, TypeError):
            continue
    return out


def switched(text: str, last_read_op: str | None) -> tuple[str, dict[str, Any]] | None:
    low = S(text).strip()
    if len(low) > 60:
        return None
    for op, rx, target, args in SWITCHES:
        if last_read_op == op and rx.search(low):
            return target, dict(args)
    return None


# ---------------------------------------------------------------------------------------------------------------------
# 3. самая большая операция
# ---------------------------------------------------------------------------------------------------------------------
_BIG = r"(?:больш\w*|крупн\w*|жирн\w*|дорог\w*|огромн\w*|значительн\w*|вяли\w*|найбольш\w*|найбуйн\w*)"
_SMALL = r"(?:маленьк\w*|мелк\w*|меньш\w*|дешев\w*|найменш\w*)"
_THING_OUT = r"(?:трат\w*|расход\w*|списани\w*|покупк\w*|платеж\w*|оплат\w*|перевод\w*|выдатк\w*|выплат\w*)"
_THING_IN = r"(?:поступлени\w*|приход\w*|зачислени\w*|доход\w*|пополнени\w*)"
_THING_ANY = r"(?:операци\w*|транзакци\w*|сумм\w*)"
SUPER_RE = re.compile(
    r"(?<![а-я])(?:(?P<sam>сам\w{2})\s+(?:(?P<big>" + _BIG + r")|(?P<small>" + _SMALL + r"))"
    r"|(?P<big2>наибольш\w*|максимальн\w*|крупнейш\w*|найбольш\w*)|(?P<small2>наименьш\w*|минимальн\w*))"
    r"(?:\s+(?:мо[яйеию]\w*|моей|по\s+сумме|разов\w+|одн\w+|карточн\w+|из\s+всех|наша?|за\s+[а-я]+\s+[а-я]+))*"
    r"\s+(?:(?P<out>" + _THING_OUT + r")|(?P<in>" + _THING_IN + r")|(?P<any>" + _THING_ANY + r"))"
)
# обратный порядок: «какой платёж был самым крупным?», «какая трата самая большая» — между ними только связка, чтобы
# «перевод на самый большой счёт» не стал поиском операции
SUPER_AFTER_RE = re.compile(
    r"(?<![а-я])(?:(?P<out>" + _THING_OUT + r")|(?P<in>" + _THING_IN + r")|(?P<any>" + _THING_ANY + r"))"
    r"\s+(?:(?:был[аио]?|были|оказал\w*|у\s+меня|мо[йяеи]|из\s+всех)\s+){0,2}"
    r"(?P<sam>сам\w{2,3})\s+(?:(?P<big>" + _BIG + r")|(?P<small>" + _SMALL + r"))"
)
SUPER_VERB_RE = re.compile(
    r"(?<![а-я])(?:на\s+что|куда)\s+(?:я\s+)?(?:больше\s+всего\s+|"
    r"сам\w+\s+больш\w+\s+)?(?:потратил\w*|заплатил\w*|отдал\w*)\s+"
    r"(?:больше\s+всего\s+)?(?:за\s+(?:один\s+)?раз|одним\s+платежом|одной\s+операцией|разом)"
)
TOP_N_RE = re.compile(
    r"(?<![а-я])(?:топ[\s-]?(?P<n1>\d{1,2})|(?P<n2>\d{1,2}|две|три|четыре|пять|десять)\s+сам\w{2}\s+(?:" + _BIG + r"))"
)
_NUM = {"две": 2, "три": 3, "четыре": 4, "пять": 5, "десять": 10}
# «самая большая категория», «самый крупный получатель», «больше всего плачу» — это группа, а не одна операция
GROUP_WORD_RE = re.compile(
    r"категори|получател|контрагент|поставщик|клиент|месяц\b|по\s+месяц|по\s+категори|стать[яеи]|"
    r"на\s+что\s+больше\s+всего|"
    r"кому|группа"
)


@dataclass
class Superlative:
    order: str  # largest | smallest
    direction: str | None  # debit | credit | None — любая
    top: int = 1
    extra: dict[str, Any] = field(default_factory=dict)


def superlative(text: str) -> Superlative | None:
    """«Моя самая большая трата за всё время» — одна операция; «три самые крупные» — три. Группа — не операция."""
    low = S(text)
    if GROUP_WORD_RE.search(low):
        return None
    top = 1
    n = TOP_N_RE.search(low)
    if n is not None:
        raw = n.group("n1") or n.group("n2")
        top = int(raw) if raw.isdigit() else _NUM.get(raw, 3)
    m = SUPER_RE.search(low)
    after = SUPER_AFTER_RE.search(low) if m is None else None
    if after is not None:
        if (after.group("any") or "").startswith("сумм") or re.search(r"лимит|тариф|комисси|депозит|вклад|овердрафт|кредит", low):
            return None
        order = "smallest" if after.group("small") else "largest"
        direction = "debit" if after.group("out") else "credit" if after.group("in") else None
        thing = after.group("out") or after.group("in") or after.group("any") or ""
        if top == 1 and after.group("sam") in ("самые", "самых") and re.search(r"(?:[ыи]|ей|ов|ий|ок)$", thing):
            top = 3  # «платежи самые крупные» — несколько
        return Superlative(order, direction, min(max(top, 1), 10))
    if m is None:
        if SUPER_VERB_RE.search(low):
            return Superlative("largest", "debit", top)
        if n is not None and (re.search(_THING_OUT, low) or re.search(_THING_ANY, low)):
            return Superlative("largest", "debit" if re.search(_THING_OUT, low) else None, top)
        return None
    if m.group("any") == "сумма" or (m.group("any") or "").startswith("сумм"):
        return None  # «минимальная сумма депозита» — условие продукта
    word = low[m.start() : m.end()]
    if re.search(r"платеж", word) and re.search(r"лимит|кредит|по\s+кредиту", low):
        return None
    if re.search(r"лимит|тариф|комисси|депозит|вклад|овердрафт", low):
        return None
    order = "smallest" if (m.group("small") or m.group("small2")) else "largest"
    direction = "debit" if m.group("out") else "credit" if m.group("in") else None
    if direction is None:
        # «глянуть траты за октябрь, какая самая крупная одна операция» — о тратах
        if re.search(_THING_OUT + r"|потратил|ушло|списал", low) and not re.search(_THING_IN + r"|пришло", low):
            direction = "debit"
        elif re.search(_THING_IN + r"|пришло|получил", low) and not re.search(_THING_OUT, low):
            direction = "credit"
    plural = bool(
        re.search(
            r"(трат[ыа]?м?и?|расход(?:ы|ов)|платеж(?:и|ей)|операци(?:и|й)|списани(?:я|й)|покупк(?:и|ок)|переводы)$",
            word,
        )
    )
    if plural and top == 1 and re.search(r"сам(?:ые|ых)|крупнейши|наибольши|максимальны[ех]", word):
        top = 3
    return Superlative(order, direction, min(max(top, 1), 10))


# ---------------------------------------------------------------------------------------------------------------------
# 4. названное и показанное
# ---------------------------------------------------------------------------------------------------------------------
CHOOSE_RE = re.compile(
    r"(?<![а-я])(?:подключ\w*|оформ\w*|закаж\w*|заказ\w*|хочу|давай\w*|беру|возьм\w*|бери|выбир\w*|выбер\w*|пусть|"
    r"открой|открыв\w*|смени\w*|поменяй\w*|перейд\w*|перевед\w*\s+на|переключ\w*|заведи|выпусти\w*|нужн[аы]|надо|"
    r"вот\s+эту|эту|остановлюсь|падключ\w*|зама[ув]\w*|хачу)(?![а-я])"
)
PRODUCT_CALLS = {
    "card_product": ("order_card", "product"),
    "plan": ("change_tariff_plan", "plan"),
    "deposit": ("create_deposit_order", "offer_id"),
}
WHAT_IS_RE = re.compile(r"(?:что|чего|шт[оа])\s+(?:\S+\s+){0,3}?(?:входит|дает|даёт|включает|уваходзить)|подробне\w*|расскаж\w*")
PRODUCT_WORD_RE = re.compile(r"карт|пакет|тариф|депозит|вклад|дэпазит|пакеты")


def _negated(text: str) -> bool:
    """«не дорогу, а обед»: названное после «не» человек как раз не хочет — имя берём только после «а»."""
    return bool(re.search(r"(?<![а-я])не\s+(?!могу|знаю|понял|понимаю)", S(text)))


def after_negation(text: str) -> str:
    low = S(text)
    m = re.search(r"(?<![а-я])не\s+[^,]+?[,\s]+а\s+", low)
    return text[m.end() :] if m else text


def choose_shown(text: str, shown: list[Shown]) -> Shown | None:
    """Что из показанного человек выбрал: по имени или по месту («вторую», «последнюю»). Вопрос — не выбор."""
    if not shown or "?" in text:
        return None
    low = S(text)
    if intent.QUESTION_WORD_RE.search(low) or intent.READ_WORDS_RE.search(low):
        return None
    words = re.findall(r"[а-яёіў\w]+", low)
    if len(words) > 10:
        return None
    part = after_negation(text) if _negated(text) else text
    ref = references.pick_named(part, shown) or references.pick_ordinal(part, shown)
    if ref is None or ref.item is None:
        return None
    if not CHOOSE_RE.search(low) and len(words) > 3:
        return None
    return ref.item


async def name_product(run: Run) -> Shown | None:
    """«Подключи дорогу», «перейди на лёгкий» без показанного списка: продукт банка, названный по имени или части
    имени. Ищем в каталоге банка, только если в реплике просьба выбрать или оформить."""
    text = run.message
    low = S(text)
    quoted = bool(re.search(r"[«\"„]", text))  # название в кавычках: «мне нужна „всё включено“ — оформляйте именно её»
    after_cards = run.session.last_read_op in ("compare_cards", "get_tariffs_and_limits", "list_cards")
    order = CHOOSE_RE.search(low) or (after_cards and NEED_RE.search(low))
    # «бизнес карта поездки» — телеграфом, одними словами-предметами: карта и её имя, вопроса нет
    short_card = len(low.split()) <= 4 and "?" not in text and bool(re.search(r"(?<![а-я])(?:бизнес[\s-]*)?карт(?:а|у|очка|очку|ка|ку)(?![а-я])", low))
    order = order or (short_card and not intent.READ_WORDS_RE.search(low) and not CARD_WORDS_RE.search(low))
    asks_order = bool(ORDER_CARD_RE.search(low))
    if not order or (intent.user_amounts(text) and not ((after_cards or quoted) and asks_order)):
        return None
    if intent.QUESTION_WORD_RE.search(low) and not ((after_cards or quoted) and asks_order):
        return None
    if "?" in text and not ((after_cards or quoted) and (asks_order or re.search(r"(?:оформ|подключ|сдела|можно|можешь|можете)", low))):
        return None
    if WHAT_IS_RE.search(low) and not asks_order:
        return None  # «а что вообще входит во „Всё включено“?» — вопрос об условиях, а не заказ
    if len(low.split()) > 9 and not orders_product(text):
        return None  # «а оформить её можно на работника, если он ИП?», «нужна карта, а не про „Поездки“» — вопросы, а не заказ
    if len(low.split()) > (80 if asks_order and (quoted or after_cards) else 30 if quoted or after_cards else 9):
        return None
    try:
        items = [Shown("card_product", id=p.id, title=p.title) for p in await run.gw.list_card_products()]
        if not (after_cards and run.session.last_read_op == "compare_cards") or re.search(r"пакет|тариф", low):
            items += [Shown("plan", id=p.id, title=p.title) for p in await run.gw.list_tariff_plans()]
    except BankError:
        return None
    if not intent.is_latin_text(text):
        text = unglued(text, [it.title for it in items])
    # «бизнес-карта» — это карта, а не пакет «Бизнес»
    plain = re.sub(r"(?i)бизнес[\s-]*карт\w*|для\s+(?:моего\s+)?бизнеса", " ", text)
    if after_cards or PRODUCT_WORD_RE.search(low):
        key = products.chosen(plain, [(i, it.title) for i, it in enumerate(items)])
        if key is not None:
            return items[key]
    part = wanted_part(plain)
    if len(low.split()) > 9 and not after_cards and not PRODUCT_WORD_RE.search(low):
        # длинная реплика без слов «карта», «пакет»: имя продукта — только то, что человек взял в кавычки
        part = " . ".join(re.findall(r"[«\"„]([^»\"“”]{2,40})[»\"“”]", part))
        if not part:
            return None
    ref = references.pick_named(part, items)
    if ref is None or ref.item is None:
        return None
    if not _named_enough(part, ref.item.title):
        return None  # «всё работает» — не карта «Всё включено»: у имени из двух слов нужно не только «всё»
    if len(low.split()) > 4 and not (PRODUCT_WORD_RE.search(low) or quoted or after_cards):
        return None  # «хочу поехать в дорогу за товаром» — не выбор продукта
    return ref.item


# просьба оформить: команда, «можно/можете оформить», «хочу/мне бы оформить»; «оформить её можно, если…» — вопрос об условиях
ORDER_CMD_RE = re.compile(
    r"(?<![а-я])(?:оформ(?:и|ите|ляй|ляйте|ляем|им|ляю|лю)|аформ(?:и|ице)|закаж(?:и|ите|ем|у)|заказываю|подключ(?:и|ите|ай|айте|им|аю)|падключы\w*|"
    r"завед(?:и|ите|ем)|выпусти(?:те)?|откро(?:й|йте|ем)|возьму|беру|бер[её]м|сдела(?:й|йте|ем)|зраби(?:це)?|давай(?:те)?|пусть\s+будет)(?![а-я])"
)
ORDER_ASK_RE = re.compile(
    r"(?<![а-я])(?:можно|можна|можешь|можете|можаце|могу|сможешь|сможете|получится|хочу|хачу|хотел\w*|нужно|надо|мне\s+бы|трэба|прошу|решил\w*|готов\w*)(?:\s+ли)?\s+"
    r"(?:\S+\s+){0,6}?(?:оформ\w*|аформ\w*|заказ\w*|подключ\w*|падключ\w*|завести|завесци|открыть|выпустить|взять|получить|сделать|перейти|сменить)(?![а-я])"
    r"|(?<![а-я])(?:оформить|заказать|подключить)\s+(?:\S+\s+){0,3}?(?:можно|можете|можешь)(?![а-я])"
)
ORDER_IF_RE = re.compile(
    r"(?<![а-я])(?:если|кали|на\s+(?:работник|сотрудник|физлиц|юрлиц|мастер|водител)\w*|сколько|что\s+(?:для\s+этого|нужно|надо|потребуется|принести)|какие\s+документ\w*|"
    r"зачем|почему|когда|как\s+(?:ее|его|это|мне|долго|потом|вообще))(?![а-я])"
)
WISH_RE = re.compile(
    r"(?<![а-я])(?:нуж(?:на|ен|но|ны)|хочу|хачу|хотел\w*|беру|возьму|давай\w*|лучше|именно|выбираю|выбер\w*|остановлюсь|остановимся|пусть|трэба|патрэбн\w*|"
    r"подход\w*|подойд\w*|интересу\w*|ладно|ок)(?![а-я])"
)


CARD_NAME_RE = re.compile(r"дорог\w*|обед\w*|поездк\w*|включен\w*|дарог\w*|абед\w*|паездк\w*|уключан\w*|уключен\w*")
ORDER_WISH_RE = re.compile(
    r"(?<![а-я])(?:хочу|хачу|хотел\w*|хочет|нужно|надо|мне\s+бы|трэба|прошу|просил\w*|решил\w*|собираюсь|планирую|думаю)\s+(?:\S+\s+){0,6}?"
    r"(?:оформить|аформиць|заказать|заказаць|завести|завесци|открыть|адкрыць|получить|подключить|падключыць|выпустить|взять)(?![а-я])"
)
ORDER_LEARN_RE = re.compile(
    r"(?:хочу|хотел\w*|надо|нужно|хачу)\s+(?:\S+\s+){0,3}?(?:понять|узнать|посмотреть|сравнить|разобраться|выбрать|уточнить|зразумець|даведацца)|карт\w*\s+(?:\S+\s+){0,3}?(?:можно|могу)\s+(?:\S+\s+)?"
    r"(?:оформить|заказать|завести)|(?:как(?:ие|ую|ая)|якия|якую)\s+(?:\S+\s+){0,4}?карт"
)
ORDER_HOW_RE = re.compile(
    r"(?:как|с\s+чего\s+начать|что\s+(?:нужно|надо|потребуется))\s*,?\s*(?:\S+\s+){0,4}?(?:завести|оформить|заказать|открыть|получить|завесци|аформиць)(?![а-я])|"
    r"(?:завести|оформить|заказать|открыть)\s+(?:\S+\s+){0,4}?(?:как|что\s+(?:нужно|надо))"
)
CARD_WORDS_RE = re.compile(r"мо[яиюейхм]+|сво[яиюей]+|украл|потерял|заблок|лимит|не\s+работ|номер|срок|комисс|обслуж|услови|сколько|стоит|пин|код")
# «„Поездки“ вроде подходят» — мнение, а не просьба
MAYBE_RE = re.compile(r"(?<![а-я])(?:вроде|кажется|наверно\w*|может\s+быть|возможно|пожалуй|нормальн\w*|неплох\w*|интересно)(?![а-я])")


def orders_product(text: str) -> bool:
    """Есть ли в реплике просьба оформить карту или пакет: предложение с командой или вежливой просьбой, а не вопрос об
    условиях. «Нужна именно „Дорога“» — просьба; «нужна карта для расчётов, а не про „Поездки“» — нет."""
    for part in re.findall(r"[^.!?…\n]+[.!?…]*", S(text)):
        asked = part.rstrip().endswith("?")
        condition = ORDER_IF_RE.search(part)
        if ORDER_CMD_RE.search(part) and not (asked and condition):
            return True
        wish, learn = ORDER_WISH_RE.search(part), ORDER_LEARN_RE.search(part)
        if wish and not (learn and learn.start() <= wish.start()):
            return True  # «хочу оформить карту „Дорога“, подскажите, как это сделать» — просьба, вопрос о порядке её не отменяет
        if ORDER_HOW_RE.search(part) and (CARD_NAME_RE.search(part) or CARD_NAME_RE.search(S(text)) and "карт" in S(text)):
            return True  # «подскажете, как мне завести карту „Всё включено“?» — названа карта, просят завести
        if ORDER_ASK_RE.search(part) and not condition:
            return True
        # «нужна карта для расчётов, а не про „Поездки“»: от названного отказались
        kept = re.sub(r"(?<![а-я])(?:а\s+)?не\s+(?:про\s+|по\s+|о\s+|на\s+|нужн\w*\s+|надо\s+)?[«\"„]?[а-я]+[»\"“]?", " ", part)
        named = re.search(r"[«\"„]|дорог|обед|поездк|включен|стартов|лёгк|легк|бизнес", kept)
        asks_about = re.search(r"услови\w*|расскаж\w*|подробн\w*|что\s+(?:\S+\s+){0,2}?входит", S(text))
        strict = condition and not re.search(r"[«\"„]", kept)
        if not asked and WISH_RE.search(part) and not strict and named and not MAYBE_RE.search(part) and not asks_about:
            return True
    return False


# «а можно её оформить прямо сейчас?» после ответа «выгоднее всего „Поездки“»: «её» — карта, которую ответ назвал одну
PRONOUN_ORDER_RE = re.compile(r"(?<![а-я])(?:ее|е[её]|эту|этой|яе|гэту|гэтую)(?:\s+(?:самую|карту|карточку|же))?(?![а-я])")


def main_card(run: Run) -> Shown | None:
    """Карта, на которую указывает «её»: в прошлом ответе главной названа одна, и просьба — оформить именно её."""
    if run.session.last_read_op != "compare_cards" or not PRONOUN_ORDER_RE.search(S(run.message)) or not orders_product(run.message):
        return None
    main = [s for s in run.session.shown if s.kind == "card_product" and s.main]
    return main[0] if len(main) == 1 else None


def _named_enough(text: str, title: str) -> bool:
    """Имя продукта из нескольких слов узнают не по одному общему слову: «всё» — ещё не «Всё включено»."""
    names = [w for w in references.title_words(title) if w not in ("все", "бизнес", "карта")]
    said = [w for w in references.norm_name(text).split() if len(w) >= 3]
    return not names or any(references.same_word(s, w) for s in said for w in names)


ORDER_CARD_RE = re.compile(r"(?<![а-я])(?:оформ\w*|аформ\w*|закаж\w*|заказ\w*|подключ\w*|падключ\w*|заведи\w*|выпусти\w*|беру|возьму)")


def unglued(text: str, titles: list[str]) -> str:
    """«а дорогумоожно оформить», «нужнадорога» — имя карты, слипшееся с соседним словом."""
    out = text
    for title in titles:
        for word in references.title_words(title):
            if len(word) < 5:
                continue
            stem = word[:-1]
            out = re.sub(rf"(?i)(?<![а-яё])({stem}[а-яё]?)(?=(?:мо+жно|нужн|надо|оформ|хочу|давай|мне|пожал))", r"\1 ", out)
            out = re.sub(rf"(?i)(?<=[а-яё]{{3}})({stem}[а-яё]?)(?![а-яё])", r" \1", out)
    return out


# «мне обед нужен», «подходит „всё включено“» — выбор после показанных карт
NEED_RE = re.compile(
    r"(?<![а-я])(?:нуж(?:на|ен|но|ны)|подход\w+|хочу|беру|возьму|давай\w*|оформ\w*|подключ\w*|закаж\w*|заказ\w*|сделай\w*|лучше|"
    r"остановлюсь|выбираю|выбер\w*|трэба|патрэбн\w*|хачу|аформ\w*|именно|зраби\w*)(?![а-я])"
)


def wanted_part(text: str) -> str:
    """Часть реплики с тем, что человек хочет: «не дорогу, а обед» — «обед»; «поездки не надо, мне обед» — без «поездок»;
    «лучше по „поездкам“… ой, нет, „всё включено“» — после «ой, нет»."""
    low = S(text)
    m = re.search(r"(?:ой|хотя|точнее|вернее|нет,?\s+(?:лучше|давай|пусть)|передумал\w*)[\s,.…]+(?:нет[\s,]+)?", low)
    if m and m.end() < len(text) - 2:
        text, low = text[m.end() :], low[m.end() :]
    if _negated(text) and re.search(r"(?<![а-я])не\s+[^,.!?]{2,40}[,\s]+а\s", low):
        text = after_negation(text)
    low = S(text)
    # «поездки не надо, мне обед нужен», «не надо мне вашу „поездки“! мне нужна „всё включено“», «нужна „дорога“, а не „поездки“»
    cut = re.sub(
        r"(?:[«\"„]?[а-я]+(?:\s+[а-я]+)?[»\"“]?\s+(?:мне\s+)?(?:(?<![а-я])не\s+(?:надо|нужн\w+|подходит|хочу)|не\s+треба|не\s+патрэбн\w+))"
        r"|(?:(?<![а-я])не\s+(?:надо|нужн\w+|хочу)\s+(?:\S+\s+){0,2}?[«\"„]?[а-я]+(?:\s+[а-я]+)?[»\"“]?)(?=[\s,.!?]|$)"
        r"|(?:,?\s*а\s+не\s+[«\"„]?[а-я]+(?:\s+[а-я]+)?[»\"“]?)"
        r"|(?:(?<![а-я])не\s+(?:про\s+|по\s+|о\s+|на\s+)?[«\"„][^»\"“]{2,30}[»\"“])"
        r"|(?:(?<![а-я])(?:вместо|заместо|замест)\s+(?:карты\s+|пакета\s+)?[«\"„]?[а-я]+[»\"“]?)"
        r"|(?:[«\"„][^»\"“]{2,30}[»\"“]\s+(?:мне\s+|нам\s+)?не\s+(?:подход\w*|падыход\w*|нрав\w*|нуж\w*|надо|трэба|патрэбн\w*))"
        r"|(?:(?<![а-я])не\s+нужн\w+\s+[«\"„]?[а-я]{4,}[»\"“]?)"
        r"|(?:^\s*(?:ну\s+)?[«\"„]?[а-я]+[»\"“]?\s+это,?\s+конечно,?\s+\S+)",
        lambda m: " " * len(m.group(0)), low,
    )  # fmt: skip
    return cut if cut.strip() and cut != low else text


def product_call(item: Shown, turn: int) -> ToolCall | None:
    got = PRODUCT_CALLS.get(item.kind)
    if got is None:
        return None
    op, arg = got
    return ToolCall(id=f"code_{turn}", name=op, arguments={arg: item.id})


async def focus_counterparty(run: Run) -> tuple[str, str] | None:
    """Получатель, о котором шла речь в прошлом ответе: (id, название). Название без id — ищем в справочнике."""
    focus = run.session.focus
    if focus is None:
        return None
    cp_id, name = focus
    try:
        if cp_id:
            cp = await run.gw.get_counterparty(cp_id)
            return cp.id, cp.name
        matches = await run.gw.search_counterparties(name)
    except BankError:
        return None
    exact = [m.counterparty for m in matches if m.counterparty.name == name]
    if len(exact) != 1:
        return None
    return exact[0].id, exact[0].name


async def counterparty_by_item(run: Run, item: Shown) -> tuple[str, str] | None:
    """Получатель строки списка: «второму», «последнему»."""
    try:
        if item.counterparty_id:
            cp = await run.gw.get_counterparty(item.counterparty_id)
            return cp.id, cp.name
        name = item.counterparty_name or item.title
        matches = await run.gw.search_counterparties(name)
    except BankError:
        return None
    exact = [m.counterparty for m in matches if m.counterparty.name == name]
    return (exact[0].id, exact[0].name) if len(exact) == 1 else None


def ask_which(run: Run, items: list[Shown]) -> None:
    """«этим ребятам» после списка, где главного нет: один вопрос с теми, кто показан."""
    seen: dict[str, Shown] = {}
    for it in items:
        key = it.counterparty_id or it.counterparty_name or it.title
        if key:
            seen.setdefault(key, it)
    options = [
        Option(id=f"o{i}", label=it.counterparty_name or it.title,
               payload={"counterparty_id": it.counterparty_id} if it.counterparty_id
               else {"answer": it.counterparty_name or it.title})
        for i, it in enumerate(list(seen.values())[:5], start=1)
    ]  # fmt: skip
    run.clarification = Clarification(
        topic="counterparty", question=texts.t("clarify.counterparty.question_shown"),
        reason=texts.t("clarify.counterparty.why"), options=options, operation="create_payment_draft",
    )  # fmt: skip


PAY_FILLERS = frozenset(
    "ка же ж мне надо нужно давай пожалуйста плиз пж еще и а ну вот сейчас быстро срочно хочу будь "
    "добр прошу денег деньги "
    "byn руб рублей за на по от с со в бы так тогда теперь сразу просто".split()
)


async def apply_references(orch: Orchestrator, run: Run) -> None:
    """Ссылки на прошлый ответ: «этим ребятам», «ему же», «вторую», «ту же сумму», «дорогу». Что понято — в
    «Предположил»; вызов, которому хватает понятого, делает код."""
    session = run.session
    # «ту же сумму», «столько же»
    got = references.same_amount(run.message, session.last_amount)
    if got is not None:
        run.message, phrase = got
        run.view.message = run.message
        run.view.human_messages[-1:] = [run.message]
        run.allowed_drafts |= intent.allowed_drafts(run.message)
        run.assumptions.append(
            Assumption(kind="reference", text=texts.t("assumptions.reference_amount", phrase=phrase.strip(),
                                                       amount=format_money(session.last_amount)))
        )  # fmt: skip
    if run.resume_call is not None or run.code_calls:
        return
    # названное из показанного или из каталога банка: «подключи дорогу», «вторую», «перейди на лёгкий»
    listed = [s for s in session.shown if s.kind in PRODUCT_CALLS]
    item = choose_shown(run.message, listed) if listed else None
    cards_shown = session.last_read_op == "compare_cards"
    quoted_order = bool(
        (re.search(r"[«\"„]", run.message) or cards_shown) and ORDER_CARD_RE.search(S(run.message))
        or cards_shown and NEED_RE.search(S(run.message))
    )
    if item is None and (not (run.allowed_drafts - {"order_card", "change_tariff_plan"}) or quoted_order):
        item = await name_product(run)
        if item is None:
            named = products.mentions(run.message, [(s.id, s.title) for s in session.shown if s.kind == "card_product"])
            item = main_card(run) if not named else None
    if item is not None:
        call = product_call(item, run.turn)
        if call is not None and orch._risk(call.name) is RiskClass.DRAFT:
            run.resume_call = call
            run.allowed_drafts |= {call.name}
            run.log.emit(
                "clarification", "user", input={"named": item.title},
                result_brief=f"человек назвал «{item.title}» — берётся названное",
            )  # fmt: skip
            return
    await _payee_reference(orch, run)


async def _payee_reference(orch: Orchestrator, run: Run) -> None:
    session = run.session
    low = S(run.message)
    paying = bool(run.allowed_drafts & {"create_payment_draft", "issue_invoice", "repeat_payment", "schedule_payment"})
    part = references.asked_part(run.message)
    if part != run.message and not (references.payee_reference(part) or references.payee_pronoun(part)):
        return  # «…я ему вчера говорил… скажи просто, сколько у меня денег»: местоимение из рассказа — не из просьбы
    ref = references.payee_reference(run.message)
    if ref is None:
        about = references.payee_pronoun(run.message) or (None if paying else _about_phrase(run.message))
        ref = (
            about
            if about is not None
            and (
                paying
                or re.search(
                    r"плат|перев|операц|реквизит|оборот|долг|сверк|сч[её]т|"
                    r"провер|унп|скинул|отправ",
                    low,
                )
            )
            else None
        )
    by_order = None
    if ref is None and paying:
        by_order = references.pick_ordinal(
            run.message, [s for s in session.shown if s.counterparty_name or s.counterparty_id]
        )
    if ref is None and by_order is None:
        return
    if by_order is not None and by_order.item is not None:
        found, phrase = await counterparty_by_item(run, by_order.item), by_order.phrase
        a, b = by_order.start, by_order.end
    else:
        found, phrase = await focus_counterparty(run), ref.phrase
        a, b = ref.start, ref.end
    if found is None:
        people = [s for s in session.shown if s.counterparty_name or s.counterparty_id]
        names = {s.counterparty_id or s.counterparty_name for s in people}
        if paying and references.payee_reference(run.message) is not None and len(names) > 1:
            ask_which(run, people)
        return
    cp_id, name = found
    if await _names_another(run, cp_id, phrase):
        return  # в реплике есть имя другого получателя: имя сильнее местоимения
    label = session.labeler.register_counterparty(name)
    cp = await run.gw.get_counterparty(cp_id)
    session.known_counterparties[label] = (cp, run.gw.last_event_id)
    run.view.reference = (cp_id, name, phrase.strip())
    run.view.last_counterparty_id = cp_id
    run.reference_span = (a, b, label)
    run.assumptions.append(
        Assumption(kind="reference", text=texts.t("assumptions.reference", phrase=phrase.strip(), object=name))
    )
    run.log.emit("clarification", "user", input={"reference": phrase.strip()},
                 result_brief="ссылка на получателя прошлого ответа")  # fmt: skip
    amounts = [x for x in intent.user_amounts(run.message) if x > 0]
    simple = run.allowed_drafts == {"create_payment_draft"} and not intent.several_asks(run.message)
    if simple and (len(amounts) == 1 or run.view.unsure_amount is not None) and _nothing_left(run.message, a, b):
        # получатель и сумма известны коду: с этим сверяется вызов модели, а не справилась — платёж готовит код
        run.expected = ExpectedPayment(
            counterparty_id=cp_id, query=name, amount=f"{amounts[0]:.2f}" if len(amounts) == 1 else None
        )


def _about_phrase(text: str) -> references.Reference | None:
    low = S(text)
    m = references.PAYEE_ABOUT_RE.search(low)
    if m is None:
        return None
    return references.Reference(phrase=text[m.start() : m.end()], start=m.start(), end=m.end())


async def _names_another(run: Run, cp_id: str, phrase: str) -> bool:
    """В реплике есть имя (слово) другого контрагента из справочника банка."""
    from apps.agent.core import payees

    try:
        book = await payees.book(run)
    except BankError:
        return False
    found = [m for m in payees.mentions(run.message, book) if m.level >= 2 and S(m.one.name if m.one else "") != S(phrase)]
    return bool(found) and all(cp_id not in {c.id for c in m.cps} for m in found)


def intent_stop_words() -> frozenset[str]:
    from apps.agent.core.orchestrator import NAME_STOPWORDS

    return frozenset(NAME_STOPWORDS) | frozenset(
        "рублей рубля рубль копеек копейки полтиной половиной еще этим этой этому ребятам парням "
        "товарищам фирме конторе "
        "скинь кинь перекинь закинь отправь переведи перечисли заплати оплати деньги денег чтобы потом "
        "тоже также назначение "
        "аренду аренда доставку доставка материалы работу работы услуги услугу товар чай".split()
    )


def _nothing_left(text: str, a: int, b: int) -> bool:
    """Кроме просьбы, получателя, суммы и назначения («за …», «на …») в реплике ничего нет: условие («если», «когда»,
    «завтра», «частями») код не отбрасывает — такую реплику разбирает модель."""
    rest = text[:a] + " " + text[b:]
    low = S(rest)
    if re.search(r"(?<![а-я])(?:если|когда|пока|кроме|завтра|послезавтра|числа|каждый|каждую|ежемесячно|частями|"
                 r"пополам|половину|остаток|все\s+деньги|после|до\s+\d|валют\w*|доллар\w*|евро|usd|eur|с\s+депозита|"
                 r"с\s+валютного|"
                 r"срочн\w*|и\s+(?:покажи|скажи|выставь|отмени|напомни))(?![а-я])", low):  # fmt: skip
        return False
    return True


# ---------------------------------------------------------------------------------------------------------------------
# 5. платёж, в котором коду понятно всё: просьба, получатель, сумма и (если назвали) назначение
# ---------------------------------------------------------------------------------------------------------------------
PAY_WORD_RE = re.compile(
    r"(?<![а-я])(?:(?:за|о|до|у)?плат(?:и|ить|ите|им|ишь|и-ка)|оплачу|перевед(?:и|ите|ем)|перевести|"
    r"перечисл(?:и|ить|ите)|"
    r"отправ(?:ь|ьте|ить|им|ляй)|вышли(?:те)?|пере?шли(?:те)?|(?:за|пере|под|с|на)?кинь(?:те)?|(?:за|пере|с)?кидай|"
    r"скидывай|кидани|(?:за|а)плаци|аплацить|заплацить|перакинь|перавядзи|отдай|внеси|сделай|подготовь|проведи|оформи|"
    r"платеж\w*|перевод\w*|оплат[уа]|платежк\w*|закин\w*|скин\w*)(?![а-я])"
)
PURPOSE_CUT_RE = re.compile(r"(?<![а-яё])(?:за|на)\s+(?!\d|счет|счёт|карт)(?P<what>[а-яёіў].*)$", re.IGNORECASE)
CURRENCY_WORD_RE = re.compile(r"(?<![а-яa-z])(?:byn|руб\w*|бел\w*\s+руб\w*|р|коп\w*)(?![а-яa-z])\.?", re.IGNORECASE)
PURPOSE_TAIL_WORDS = re.compile(
    r"[\s,]+(?:плиз|плз|пожалуйста|пж|пжл|пожалуста|спасибо|спс|быстро|сейчас|сегодня|ок|давай|ладно)\s*[.!]*$",
    re.IGNORECASE,
)


@dataclass
class ExpectedPayment:
    """Платёж, который код понял из реплики целиком: с ним сверяется вызов модели (получатель и сумма — код), а если
    модель спросила лишнее или ответила текстом, платёж готовит код."""

    counterparty_id: str | None
    query: str
    amount: str | None = None
    purpose: str = ""

    def calls(self, turn: int) -> list[ToolCall]:
        if self.counterparty_id is None:
            return [ToolCall(id=f"code_find_{turn}", name="find_counterparty", arguments={"query": self.query})]
        args: dict[str, Any] = {"counterparty_id": self.counterparty_id}
        if self.amount:
            args["amount"] = self.amount
        if self.purpose:
            args["purpose"] = self.purpose
        return [ToolCall(id=f"code_{turn}", name="create_payment_draft", arguments=args)]


async def plain_payment(orch: Orchestrator, run: Run) -> ExpectedPayment | None:
    """«Заплати Ковалёву 800 за аренду»: получатель найден в справочнике, сумма одна, лишних слов нет — код понял
    платёж целиком. Хоть одно непонятое слово — None: реплику разберёт модель."""
    if run.allowed_drafts != {"create_payment_draft"} or run.view.attachment is not None or run.qa:
        return None
    text = run.message
    low = S(text)
    if "?" in text or intent.several_asks(text) or intent.FOLLOW_UP_RE.search(low) and len(low.split()) <= 2:
        return None
    if not _nothing_left(text, 0, 0) or run.scam_said or intent.NEW_IBAN_RE.search(re.sub(r"\s+", "", text).upper()):
        return None
    amounts = [x for x in intent.user_amounts(text) if x > 0]
    unsure = run.view.unsure_amount
    if not (len(amounts) == 1 and unsure is None or not amounts and unsure is not None):
        return None
    from apps.agent.tools.ops.payment import foreign_amount, invoice_number_in

    if foreign_amount(text) is not None or invoice_number_in(text):
        return None
    rest = text
    if unsure is not None and unsure.text in rest:
        rest = rest.replace(unsure.text, " ", 1)
    cut = PURPOSE_CUT_RE.search(rest)
    purpose = ""
    if cut is not None:
        purpose = PURPOSE_TAIL_WORDS.sub("", cut.group("what").strip()).strip(" .,!")
        head = "на" if S(rest[cut.start() : cut.start() + 2]) == "на" else "за"
        if (
            len(purpose) > 120
            or intent.user_amounts(purpose)
            or re.search(r"(?<![а-я])(?:и|а\s+также|потом|затем|но|чтобы)(?![а-я])", S(purpose))
        ):
            return None
        rest = rest[: cut.start()]
        purpose = (
            texts.t("purpose_templates.from_words", words=purpose)
            if head == "за"
            else f"{purpose[:1].upper()}{purpose[1:]}"
        )
    rest = intent.USER_AMOUNT_RE.sub(" ", rest)
    rest = CURRENCY_WORD_RE.sub(" ", rest)
    rest = PAY_WORD_RE.sub(" ", S(rest).replace("-ка", " ").replace("-то", " "))
    words = [w for w in re.findall(r"[а-яёa-z0-9][а-яёa-z0-9-]*", rest) if w not in PAY_FILLERS and not w.isdigit()]
    words = [w for w in words if w not in ("ип", "ооо", "чуп", "оао", "зао", "уп", "мне", "пожалуйста", "срочный")]
    if not words or len(words) > 5:
        return None
    from apps.agent.tools.ops.counterparty import pick
    from apps.agent.tools.payee_match import refine, strength

    query = " ".join(words)
    try:
        found = pick(await run.gw.search_counterparties(query))
        if not found and len(words) > 1:
            found = pick(await run.gw.search_counterparties(words[0]))
    except BankError:
        return None
    found = refine(found, words[0] if len(words) > 1 else query, text)
    if not found:
        return None
    # каждое слово, которое осталось, обязано быть словом из названия получателя
    for w in words:
        if not any(strength(w, m) >= 2 for m in found):
            return None
    amount = f"{amounts[0]:.2f}" if len(amounts) == 1 else None
    for m in found:
        run.session.labeler.register_counterparty(m.counterparty.name, m.counterparty.unp, m.counterparty.iban)
    if len(found) == 1 and all(strength(w, found[0]) == 3 for w in words):
        return ExpectedPayment(found[0].counterparty.id, query, amount, purpose)
    # похожих несколько или опечатка — «кого именно» спросит поиск получателя, с вариантами; сумма и назначение ждут
    args: dict[str, Any] = {}
    if amount:
        args["amount"] = amount
    if purpose:
        args["purpose"] = purpose
    run.session.pending_payment = args
    return ExpectedPayment(None, query, amount, purpose)
