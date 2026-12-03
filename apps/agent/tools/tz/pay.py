"""Платёж в банке из ТЗ: повторить прошлый или подготовить новый (DRAFT).

Операция решает то, чего в учебных банках нет, и говорит об этом человеку:
- у клиента несколько счетов — повтор идёт с того же счёта, что прошлый платёж, и счёт назван;
- денег на этом счёте не хватает — документ не готовится, названа точная нехватка и другой свой счёт, если он есть;
- у получателя несколько счетов (два в справочнике или в справочнике один, а в прошлых платежах другой) — вопрос
  с вариантами, помощник счёт не выбирает;
- получателя нет в справочнике — реквизиты из прошлого платежа, и сказано, из какого.

Сам документ создаёт общая операция `create_payment_draft`: те же проверки, тот же отпечаток, та же подпись человеком.
"""

# ruff: noqa: E501  — длинные строки: шаблоны ответов с подстановками

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from pydantic import Field

from apps.agent import texts
from apps.agent.explain.errors import explain_bank_error
from apps.agent.tools.context import Clarification, OpContext, OpResult
from apps.agent.tools.ops.payment import CreatePaymentDraftInput, create_payment_draft
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.tz.common import (
    HISTORY_FROM,
    Purse,
    T,
    assume,
    call_option,
    choose,
    gap,
    payee_tail,
    payments_to,
    purses,
    resolve_payee,
    variants_of,
)
from apps.common.agent_response import Option, ResponseView
from apps.common.bank import EDITABLE_STATUSES, BankError, BankErrorCode, Transaction
from apps.common.money import format_date, format_money, parse_amount
from apps.common.operations import RiskClass

NAME = "tz_payment"


class PaymentInput(OpInput):
    counterparty_id: str | None = Field(default=None, max_length=64, description="Контрагент или его счёт-вариант")
    query: str | None = Field(default=None, max_length=80, description="Как человек назвал контрагента")
    repeat: bool = Field(default=True, description="Повторить последний платёж этому контрагенту")
    amount: str | None = Field(default=None, max_length=20, description="Сумма, если человек её назвал")
    purpose: str | None = Field(default=None, max_length=210, description="Назначение, если человек его назвал")
    from_account_id: str | None = Field(default=None, max_length=64, description="Счёт списания, если выбран")
    document_id: str | None = Field(default=None, max_length=32, description="Повторить этот документ: реквизиты из него")
    favorite: bool = Field(default=False, description="Образец — избранный документ (шаблон) этого контрагента")
    allow_duplicate: bool = Field(default=False, description="Человек подтвердил: нужен второй такой же документ")


STATUS_WORDS = {"draft": "черновик", "awaiting_signature": "ждёт подписи"}

# --- назначение — только суть (запись 02.12 11:45, п. 2) -------------------------------------------------------------
_W = r"(?<![а-яё])"
# хвосты «скажу потом / не помню»: недостающее человек назовёт следующей репликой. В назначение не идут, а маршрут кода
# не читает «какой» и «сумму» в них как вопрос (tz_route.later_tail_cut)
LATER_RE = re.compile(r"[,;.]?\s*" + _W + r"(?:получател\w*|сумм\w*|сч[её]т\w*(?:\s+получател\w*)?|реквизит\w*|назначени\w*|детал\w*|остальн\w*(?:\s+детал\w*)?|номер\w*\s+договор\w*)\s+(?:\S+\s+){0,2}?(?:уточн\w*|скаж\w*|назов\w*|пришл\w*|дам|сообщ\w*|укаж\w*|подбира\w*|позже|потом|отдельн\w*|следующ\w*|дальше|пока\s+не\s+\w+)\b.*$", re.I)
UNSURE_RE = re.compile(r"[,;.]?\s*" + _W + r"(?:(?:я\s+)?(?:ещ[её]|пока)\s+не\s+(?:решил\w*|определил\w*|выбрал\w*|знаю|уверен\w*)|не\s+помню).*$", re.I)
WHICH_RE = re.compile(r"[,;.]\s*(?:на\s+)?(?:как\w+|куда|кому)\s+(?:\S+\s+){0,3}?(?:сч[её]т\w*|получател\w*|реквизит\w*).*$", re.I)
LATER_RES = (LATER_RE, UNSURE_RE, WHICH_RE)
SERVICE_RES = [
    re.compile(r"[.!;,]\s*(?:я\s+(?:проверю|подпишу|сверю)\b|(?:я\s+)?(?:подпишу|подтвержу)\s+сам\b|хочу\s+(?:увидеть|проверить)\s+карточку\b).*", re.I),
    # «…, получателя уточню», «сумму скажу следующим сообщением», «счёт укажу отдельно», «остальные детали дам дальше»
    LATER_RE,
    re.compile(r"[,;.]?\s*" + _W + r"(?:втор\w+|лишн\w+)\s+(?:документ\w*|плат[её]ж\w*|черновик\w*)\s+не\s+нуж\w*.*$", re.I),
    re.compile(r"[,;.]?\s*" + _W + r"(?:остальное|прочее)\s+(?:как\s+сказал\w*|не\s+меняй\w*|оставь\w*).*$", re.I),
    re.compile(r"[,;.]?\s*" + _W + r"(?:этого|этот|в\s+этом)\s+черновик\w*.*$", re.I),
    # «Получатель либо Альфа, либо Бета, ещё не решил»: выбор получателя — не назначение
    re.compile(r"[,;.]?\s*" + _W + r"получател\w*\s+(?:\S+\s+)?(?:либо|или|то\s+ли)(?![а-яё]).*$", re.I),
    UNSURE_RE,
    # «…, на какой из её счетов — не помню»: вопрос о счёте получателя — не назначение
    WHICH_RE,
    # «— это предыдущая задача из заметок»: пояснение к цитате, а не назначение
    re.compile(r"[»\"]?\s*[—–-]\s*это\s+(?:\S+\s+)?(?:предыдущ|стар|прошл|задач|пример|из\s+заметок)\w*.*$", re.I),
    # «со счёта 0010», «с первого счёта», «с основного»: счёт списания — не назначение (экзамен D: x056, x057, x061, x065)
    re.compile(r"[,;.]?\s*" + _W + r"(?:со|с)\s+(?:сч[её]т\w*\s*(?:№\s*)?(?:…|\.{2,3})?\s*\d{3,}|(?:перв|втор|трет|основн|друг|другого|нашего|моего)\w*(?:\s+сч[её]т\w*)?|сч[её]т\w*)(?![а-яё\d])", re.I),
    # «пожалуйста», «пжлста», «плиз» — вежливость, а не назначение
    re.compile(r"[,;.]?\s*" + _W + r"(?:пожалуйста|пожалуйсто|пжлст\w*|пжл|плиз|плз|pls|please)(?![а-яё])", re.I),
    # «243.60», «215 рублей» внутри назначения — сумма платежа, она уже в документе
    re.compile(r"[,;.]?\s*(?<![№\d/.,-])(?<!договору\s)(?<!договор\s)(?<!№\s)\d[\d\s]*[.,]\d{2}(?![\d.,])\s*(?:byn|бел\w*\s+руб\w*|руб\w*|р\.)", re.I),
    re.compile(r"[,;.]?\s*(?<![№\d/.,-])\d[\d\s]*\s*(?:byn|бел\w*\s+руб\w*|рубл\w*|руб\.?|р\.)(?![а-яё])", re.I),
    # «Сумма 200 рублей», «сумма ,» — поле суммы внутри назначения: сумма уже в документе
    re.compile(r"[,;.]?\s*" + _W + r"сумм\w*\s*[:—-]?\s*\d[\d\s]*(?:[.,]\d{1,2})?\s*(?:byn|бел\w*\s+руб\w*|руб\w*|р\.)?(?![а-яё])", re.I),
    re.compile(r"[,;.]?\s*" + _W + r"(?:сумм\w*|получател\w*|сч[её]т\w*)\s*(?=[,;.]|$)", re.I),
]
# сумма названа, но не годится: ноль или минус
ZERO_SAID_RE = re.compile(r"(?<![\d.,])0(?:[.,]0{1,2})?\s*(?:byn|бел\w*\s+руб\w*|руб\w*|р\.)(?![а-яё])|(?<![а-яё])(?:на|в)\s+0(?:[.,]0{1,2})?(?![\d.,])|(?:^|\s)[-−–]\s?\d|(?<![а-яё])минус\s+\d", re.I)
# Добавка относится к взятому из банка образцу. Величина изменения никогда не становится суммой поручения.
REPEAT_DELTA_RE = re.compile(
    r"(?<!\w)на\s+(?P<delta>\d{1,12}(?:[.,]\d{1,2})?)\s*(?:byn\s*|руб(?:ль|ля|лей)?\s*)?"
    r"(?P<direction>больше|меньше)\s*[.!]?\s*$", re.I
)


def repeat_delta(text: str) -> re.Match[str] | None:
    match = REPEAT_DELTA_RE.search(text)
    if not match:
        return None
    prefix = text[:match.start()]
    if re.search(r"\d|назначени|основани|или\b|либо\b", prefix, re.I):
        return None
    return match if re.search(r"\bповтор(?:и|ите|ить)\b", prefix, re.I) else None


# у повтора своя сумма: «но сумму поставь 1600», «на этот раз 1600», «только сумма 1600»
NEW_AMOUNT_RE = re.compile(
    r"(?<![а-яё])(?:сумм\w*(?:\s+(?:\S+\s+){0,2}?(?:поставь|сделай|измени\w*|замени\w*|поменяй|укажи|пусть\s+будет|будет|на))?\s*[:—–-]?|"
    r"на\s+этот\s+раз(?:\s+на)?|но\s+(?:уже\s+)?на)\s*(?P<sum>\d[\d\s]*(?:[.,]\d{1,2})?)(?![\d.,])"
)
# назначения ещё нет: «назначение пока подбираю», «основание уточню» — это не текст назначения (q131)
NOT_YET_RE = re.compile(r"^(?:(?:пока|ещ[её]|потом|позже|сейчас)\s+)*(?:не\s+)?(?:подбира\w*|подберу|уточн\w*|думаю|придумаю|не\s+знаю|решу|скажу|сообщу|напишу|дам)(?![а-яё])", re.I)
LEAD_RE = re.compile(r"^(?:(?:нет|стоп|ладно|короче|ну|хорошо|ок|окей|итак)[\s,.!:—-]+)+", re.I)
MONTH_FORMS = [
    ("январь", "января", "январе"), ("февраль", "февраля", "феврале"), ("март", "марта", "марте"), ("апрель", "апреля", "апреле"),
    ("май", "мая", "мае"), ("июнь", "июня", "июне"), ("июль", "июля", "июле"), ("август", "августа", "августе"),
    ("сентябрь", "сентября", "сентябре"), ("октябрь", "октября", "октябре"), ("ноябрь", "ноября", "ноябре"), ("декабрь", "декабря", "декабре"),
]  # fmt: skip
MONTH_ANY_RE = re.compile(_W + r"(" + "|".join(f for forms in MONTH_FORMS for f in forms) + r")(?![а-яё])", re.I)
SWAP_RE = re.compile(_W + r"(?:поменя\w*|замени\w*|измени\w*|исправ\w*|смени\w*|вместо)" + r"(?![а-яё])", re.I)


def _without_amount(text: str, amount: Decimal | None) -> str:
    """«единый налог за январь 215» при платеже 215,00: сумма в назначении — лишняя, она уже в документе. Номер договора,
    счёта и количество («по договору 45», «№ 215», «за 3 коробки») не трогаем."""
    if amount is None or amount <= 0:
        return text
    forms = {f"{amount:.2f}", f"{amount:.2f}".replace(".", ",")} | ({str(int(amount))} if amount == amount.to_integral_value() else set())
    # только «голая» сумма: в конце, перед знаком или перед «со счёта» / «руб.»; «3 коробки» — количество, не сумма
    pattern = re.compile(r"(?<![\d.,№/])(" + "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True)) + r")(?![\d.,])"
                         r"(?=\s*(?:[,;.!]|$|со?\s|byn|бел|руб|р\.))", re.I)

    def drop(m: re.Match[str]) -> str:
        before = text[max(0, m.start() - 14) : m.start()].lower()
        return m.group(0) if re.search(r"(?:договор\w*|сч[её]т\w*|акт\w*|накладн\w*|№)\s*$", before) else ""

    return pattern.sub(drop, text)


def purpose_core(text: str | None, amount: Decimal | None = None) -> str | None:
    """Назначение без служебных слов и обрывков просьбы: «за расходники, получателя уточню» → «за расходники»."""
    if not text:
        return text
    out = LEAD_RE.sub("", text.strip())
    if NOT_YET_RE.match(out):
        return None
    for rx in SERVICE_RES:
        out = rx.sub("", out)
    out = _without_amount(out, amount)
    out = re.sub(r"\s*([,;.])\s*[,;.]+", r"\1", out)  # «за аренду. , номер договора» → «за аренду, номер договора»
    out = re.sub(r"\.\s+(?=[а-яё])", ", ", out)  # оборванная фраза после точки — продолжение назначения
    out = re.sub(r"\s{2,}", " ", out).strip(" ,;.—-")
    return out or None


def month_of(word: str) -> tuple[int, int] | None:
    low = word.lower()
    for i, forms in enumerate(MONTH_FORMS):
        if low in forms:
            return i, forms.index(low)
    return None


def swap_month(purpose: str | None, message: str) -> str | None:
    """«Повтори аренду, только поменяй месяц на декабрь»: в назначении меняется только месяц, остальное — как было (С4)."""
    if not purpose or not SWAP_RE.search(message):
        return purpose
    said = [m for m in (month_of(w) for w in MONTH_ANY_RE.findall(message)) if m is not None]
    if not said:
        return purpose
    target = said[-1][0]

    def put(m: re.Match[str]) -> str:
        found = month_of(m.group(1))
        if found is None:
            return m.group(1)
        word = MONTH_FORMS[target][found[1]]
        return word.capitalize() if m.group(1)[:1].isupper() else word

    return MONTH_ANY_RE.sub(put, purpose)


def _in_words(purpose: str, session: Any) -> bool:
    """Назначение сказал сам человек: его слова есть в репликах разговора (а не пересказ модели)."""
    said = " ".join([str(getattr(session, "message", "") or ""), *[str(x) for x in (getattr(session, "human_messages", None) or [])]])
    words = [w for w in re.findall(r"[а-яёa-z0-9]{3,}", purpose.lower().replace("ё", "е"))]
    low = said.lower().replace("ё", "е")
    return bool(words) and sum(w[:5] in low for w in words) >= max(1, (len(words) * 2 + 2) // 3)


def _norm(text: str | None) -> str:
    return " ".join((text or "").lower().replace("ё", "е").split()).strip(" .,«»\"")


async def same_waiting(ctx: OpContext, payee_id: str, payee_iban: str, amount: Decimal | None, purpose: str | None) -> Any | None:
    """Дублей нет (запись человека 02.12 11:45, п. 2): черновик или документ на подписи тому же получателю на ту же
    сумму (и с тем же назначением, если оно названо) уже есть — его и показать. Назначение другое — это другой платёж."""
    if amount is None:
        return None
    try:
        docs, _ = await ctx.gw.tracked("list_documents", limit=500)
    except BankError:
        return None
    head = payee_id.split("~", 1)[0]
    for d in docs:
        if d.status not in EDITABLE_STATUSES or d.payee is None or d.amount is None or d.amount != amount:
            continue
        if d.payee.id.split("~", 1)[0] != head and not (payee_iban and d.payee.iban == payee_iban):
            continue
        theirs = d.fields.purpose if d.fields is not None else ""
        if purpose and theirs and _norm(purpose) != _norm(theirs):
            continue
        return d
    return None


def _variant_label(v: dict[str, Any]) -> str:
    if v["source"] == "directory":
        paid = [str(x) for x in (v.get("document_ids") or []) if x]
        if paid and v.get("last_paid"):
            # счёт из справочника, по которому уже платили: обе пометки — откуда счёт и каким платежом он подтверждён
            return texts.t("tz.write.option_directory_paid", acc=payee_tail(v["iban"]), number=paid[0], date=format_date(v["last_paid"]))
        return T("ask.payee_account.option_directory", acc=payee_tail(v["iban"]))
    paid = format_date(v["last_paid"]) if v.get("last_paid") else ""
    number = (v["document_ids"] or [""])[0]
    return T("ask.payee_account.option_document", acc=payee_tail(v["iban"]), number=number, date=paid)


def _source(found: list[Purse], chosen: str | None, usual: str | None, repeat: bool, amount: Decimal | None) -> Purse | None:
    """Счёт списания: выбранный человеком; у повтора — счёт прошлого платежа; у нового платежа — свой счёт с известным
    остатком, на котором хватает денег (не хватает ни на одном — привычный, иначе самый полный)."""
    by_id = {p.acc.id: p for p in found}
    if chosen and chosen in by_id:
        return by_id[chosen]
    if repeat and usual in by_id:
        return by_id[usual]
    own = [p for p in found if p.listed]
    known = [p for p in own if p.balance is not None]
    if amount is not None:
        enough = [p for p in known if p.balance is not None and p.balance >= amount]
        if enough:
            return next((p for p in enough if p.acc.id == usual), enough[0])
    habit = by_id.get(usual or "")
    if habit is not None and habit.listed and habit.balance is not None:
        return habit
    return (sorted(known, key=lambda p: p.balance or 0, reverse=True) or own or found or [None])[0]


async def _replacing(ctx: OpContext) -> Any | None:
    """Черновик, который этим ходом поправляют («давай всё-таки Альфе», «поправь сумму этого черновика»). В банке из ТЗ
    его правят на месте — тот же номер, второго документа нет: отмены в API нет, отменённый остался бы пустым черновиком."""
    for doc_id in reversed(ctx.session.replacing):
        try:
            doc = await ctx.gw.get_document(doc_id)
        except BankError as err:
            if err.code is not BankErrorCode.NOT_FOUND:
                raise
            continue
        if doc.status in EDITABLE_STATUSES and doc.fields is not None and doc.type == "payment_order":
            return doc
    return None


class _InPlace:
    """Тот же шлюз банка, только «создать платёж» правит черновик поправки: те же проверки общей операции платежа, тот же
    номер документа, новые поля. Остальные вызовы — как есть."""

    def __init__(self, gw: Any, doc: Any, state: dict[str, Any]) -> None:
        self._gw, self._doc, self._state = gw, doc, state

    def __getattr__(self, name: str) -> Any:
        return getattr(self._gw, name)

    async def create_payment_draft(self, draft: Any, *, idempotency_key: str) -> Any:
        old, f = self._doc, self._doc.fields
        patch: dict[str, Any] = {}
        if f.counterparty_id != draft.counterparty_id:
            patch["counterparty_id"] = draft.counterparty_id
        if old.amount != draft.amount:
            patch["amount"] = f"{draft.amount:.2f}"
        if (f.purpose or "") != (draft.purpose or ""):
            patch["purpose"] = draft.purpose
        if f.from_account_id != draft.from_account_id:
            patch["from_account_id"] = draft.from_account_id
        self._state["changed"] = list(patch)
        doc = old if not patch else await self._gw.update_draft(old.id, patch, idempotency_key=idempotency_key, expected_fingerprint=old.fingerprint)
        self._state["patched"] = doc
        return doc


class _Phases:
    """Шаги операции заново берут вид шлюза для каждого шага: правка на месте должна пережить и их."""

    def __init__(self, inner: Any, wrap: Any) -> None:
        self._inner, self._wrap = inner, wrap

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def begin(self, ctx: OpContext, key: str) -> None:
        await self._inner.begin(ctx, key)
        ctx.gw = self._wrap(ctx.gw)

    async def end(self, ctx: OpContext, brief: str, status: str = "ok") -> None:
        await self._inner.end(ctx, brief, status)
        ctx.gw = self._wrap(ctx.gw)


async def _in_place(ctx: OpContext, target: Any, draft_args: CreatePaymentDraftInput) -> tuple[OpResult, dict[str, Any]]:
    """Общая операция платежа, но документ поправки правится, а не создаётся заново."""
    state: dict[str, Any] = {}

    def wrap(gw: Any) -> Any:
        return gw if isinstance(gw, _InPlace) else _InPlace(gw, target, state)

    real_phases = ctx.phases
    ctx.gw = wrap(ctx.gw)
    if real_phases is not None:
        ctx.phases = _Phases(real_phases, wrap)
    try:
        made = await create_payment_draft(ctx, draft_args)
    finally:
        ctx.phases = real_phases
        if isinstance(ctx.gw, _InPlace):
            ctx.gw = ctx.gw._gw
    return made, state


def _not_filled(doc: Any) -> Any | None:
    """Банк создал документ, но не заполнил его (сбой на заполнении, s21 fill/500): ни суммы, ни получателя, статус не
    «к подписи». Такой документ — не черновик платежа: подписывать нечего."""
    if doc is None:
        return None
    if doc.status in EDITABLE_STATUSES and doc.amount is not None and doc.amount > 0 and doc.payee is not None:
        return None
    return doc


def _empty_draft(ctx: OpContext, doc: Any, result: OpResult) -> OpResult:
    """Честно: банк не заполнил документ — «черновик подготовлен» не говорим, карточку подписи не показываем."""
    err = BankError(BankErrorCode.BANK_UNAVAILABLE, "Банк не заполнил документ", details={"document_id": doc.id})
    info = explain_bank_error(err, stage="draft")
    note = texts.t("tz.write.not_filled", number=doc.number)
    info = info.model_copy(update={"why": f"{info.why} {note}".strip()})
    ctx.facts.text(texts.label("doc_number"), doc.number, step=ctx.step_id, event=ctx.gw.last_event_id)
    out = OpResult(status="error", error=info, brief=note)
    out.assumptions = result.assumptions
    return out


def _account_line(found: list[Purse], purse: Purse, named: str | None, last: Any, payee: str, repeat: bool) -> str:
    """Счёт списания и почему он: выбран человеком, с него шёл образец или прошлый платёж этому получателю, на нём хватает
    денег. Счёт помощник не выбирает молча (отчёт команды: «счёт …0020 выбран без указания и не объяснён»)."""
    others = [p for p in found if p.listed and p.acc.id != purse.acc.id]
    if named or not others:
        return T("pay.from_account", acc=purse.name)
    if last is not None and last.account_id == purse.acc.id and last.document_id:
        key = "account_sample" if repeat else "account_habit"
        return texts.t(f"tz.write.{key}", acc=purse.name, counterparty=payee, number=last.document_id)
    return texts.t("tz.write.account_enough", acc=purse.name, other=", ".join(p.name for p in others))


async def tz_payment(ctx: OpContext, args: PaymentInput) -> OpResult:
    mine = args.model_dump(exclude_none=True)
    step = ctx.step_id
    result = OpResult()
    notes: list[str] = []

    await ctx.begin_phase("tz_payee")
    sample = None  # документ-образец: назван номером или взят из избранного
    if args.document_id:
        try:
            sample, _ = await ctx.gw.tracked("get_document", args.document_id.lstrip("№ ").strip())
        except BankError as err:
            if err.code is not BankErrorCode.NOT_FOUND:
                raise
        if sample is None or sample.payee is None or sample.amount is None:
            line = T("pay.no_document", number=args.document_id)
            await ctx.end_phase(line, "error")
            return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    cp = await resolve_payee(ctx, NAME, sample.payee.id if sample is not None else args.counterparty_id, args.query, mine)
    if isinstance(cp, OpResult):
        await ctx.end_phase(cp.brief or T("phase.payee_asked"), "clarification" if cp.clarification else "ok")
        return cp
    if sample is None and args.favorite:
        docs, _ = await ctx.gw.tracked("list_documents", limit=500)
        head = cp.id.split("~", 1)[0]
        marked = [d for d in docs if d.details.get("favorite") and d.payee is not None and d.amount is not None
                  and d.payee.id.split("~", 1)[0] == head]  # fmt: skip
        if not marked:
            line = T("pay.no_favorite", counterparty=cp.name)
            await ctx.end_phase(line)
            options = [call_option(1, T("ask.no_favorite.last"), NAME, counterparty_id=cp.id, repeat=True),
                       Option(id="cancel", label=T("ask.other_account.cancel"), payload={"action": "cancel"})]  # fmt: skip
            return choose(NAME, "no_favorite", options, counterparty=cp.name)
        sample = marked[0]
        cp, _ = await ctx.gw.tracked("get_counterparty", sample.payee.id)
    variants = await variants_of(ctx, cp)
    chosen = next((v for v in variants if v["counterparty_id"] == cp.id), None)
    await ctx.end_phase(T("phase.payee_accounts", counterparty=cp.name, count=str(len(variants))))

    await ctx.begin_phase("tz_sample")
    rows = await payments_to(ctx, cp, HISTORY_FROM, ctx.today)
    last = rows[0][0] if rows else None
    if sample is not None:
        # образец — названный документ: сумма, назначение и счёт списания из него
        last = next((t for t, _ in rows if t.document_id == sample.id), None) or last
        if last is not None and last.document_id != sample.id and sample.fields is not None:
            last = last.model_copy(update={"amount": sample.amount, "purpose": sample.fields.purpose,
                                           "account_id": sample.fields.from_account_id, "document_id": sample.id,
                                           "booked_at": sample.created_at})  # fmt: skip
        elif last is None and sample.fields is not None and sample.amount is not None:
            # образец только что подписан и ещё не исполнен, а исполненных платежей этому получателю нет: образец — он сам
            last = Transaction(id=f"tx_{sample.id}", account_id=sample.fields.from_account_id, booked_at=sample.created_at,
                               direction="debit", amount=sample.amount, currency=sample.currency, counterparty_id=cp.id,
                               counterparty_name=cp.name, purpose=sample.fields.purpose, document_id=sample.id)  # fmt: skip
    if args.repeat and last is None:
        line = T("pay.nothing_to_repeat", counterparty=cp.name)
        await ctx.end_phase(line)
        return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    # сумма и назначение: из просьбы или из ответа человека на вопрос (его записывает код разговора в `resolved`)
    named = args.amount or str(ctx.session.resolved.get("amount") or "")
    if not named and args.repeat and (m := NEW_AMOUNT_RE.search((ctx.session.message or "").lower().replace("ё", "е"))) is not None:
        named = m.group("sum")  # «повтори платёж № 20095192, но сумму поставь 1600»: сумма — новая, остальное — из образца (x064)
    said = parse_amount(named) if named else None
    delta = repeat_delta(ctx.session.message or "") if args.repeat and last is not None else None
    if delta:
        change = Decimal(delta["delta"].replace(",", "."))
        said = last.amount + change if delta["direction"].lower() == "больше" else last.amount - change
    if (delta and said <= 0) or (not args.repeat and (said is None or said <= 0) and ZERO_SAID_RE.search(ctx.session.message or "")):
        # «на 0,00 BYN», «на минус 300»: сумму называет человек — прошлую «как в прошлый раз» не подсовываем (q092)
        line = texts.t("write_guard.zero")
        await ctx.end_phase(line, "clarification")
        return OpResult(status="clarification", brief=line, clarification=Clarification(
            topic="amount", question=line, reason=texts.t("tz.write.which_amount_why"), options=[], operation=NAME))  # fmt: skip
    amount: Decimal | None = said if said is not None else (last.amount if args.repeat and last is not None else None)
    told = purpose_core(args.purpose, said)
    explicit = re.search(r"(?<![а-яё])(?:назначени|основани)", (ctx.session.message or "").lower())
    if told and args.repeat and last is not None and not (explicit and _in_words(told, ctx.session)):
        # повтор: назначение — из платежа-образца; «за аренду» в «повтори платёж Лямбде за аренду» — какой платёж, а не
        # новое назначение, а пересказ моделью («Оплата аренды за декабрь») теряет «по договору аренды № 7» (С4).
        # Своё назначение у повтора — только словом «назначение» / «основание»
        told = None
    purpose = told or (last.purpose if args.repeat and last is not None else None)
    if args.repeat and last is not None and not told:
        purpose = swap_month(purpose, ctx.session.message)  # «только поменяй месяц на декабрь»
    if args.repeat and last is not None:
        notes.append(T("pay.sample", number=last.document_id or "", date=format_date(last.booked_at.date()),
                       amount=format_money(last.amount, last.currency)))  # fmt: skip
        await ctx.end_phase(notes[0])
    else:
        await ctx.end_phase(T("phase.new_payment"))

    # сначала деньги: если на счёте не хватает, спрашивать про счёт получателя незачем
    await ctx.begin_phase("tz_account")
    found = await purses(ctx)
    target = await _replacing(ctx)  # поправка черновика: правим его, а не создаём второй
    if ctx.session.replacing and target is None:
        line = texts.t("write_guard.missing_edit")
        await ctx.end_phase(line, "error")
        return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    named_account = args.from_account_id or str(ctx.session.resolved.get("tz_account") or "") or None
    if target is not None and not named_account:
        named_account = target.fields.from_account_id  # счёт списания поправка не меняет, если о нём не сказали
    purse = _source(found, named_account, last.account_id if last is not None else None, args.repeat, amount)
    if purse is None:
        line = T("money.no_accounts")
        await ctx.end_phase(line, "error")
        return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    if not purse.listed:
        notes.append(T("pay.account_mismatch", acc=purse.name))
        gap(result, "foreign_account", acc=purse.name)
    if amount is not None and purse.balance is not None and purse.balance < amount:
        lack = amount - purse.balance
        lines = [T("pay.short", acc=purse.name, balance=format_money(purse.balance), amount=format_money(amount),
                   lack=format_money(lack))]  # fmt: skip
        if not purse.listed:
            lines.append(T("pay.account_mismatch", acc=purse.name))
        f_bal = ctx.facts.money(T("label.balance", acc=purse.name), purse.balance, step=step, event=purse.event)
        f_amt = ctx.facts.money(T("label.payment_amount"), amount, step=step, event=rows[0][1] if rows else None,
                                source="bank" if said is None else "user")  # fmt: skip
        ctx.facts.money(T("label.lack"), lack, step=step, event=None, source="calc", derived_from=[f_amt.id, f_bal.id],
                        formula=f"{f_amt.id} − {f_bal.id}")  # fmt: skip
        others = [p for p in found if p.listed and p.acc.id != purse.acc.id and p.balance is not None and p.balance >= amount]
        await ctx.end_phase(lines[0], "error")
        if others:
            options: list[Option] = [
                call_option(i, T("ask.other_account.option", acc=p.name, balance=format_money(p.balance or 0)), NAME,
                            **{**mine, "counterparty_id": cp.id, "query": None, "from_account_id": p.acc.id})
                for i, p in enumerate(others, start=1)
            ]  # fmt: skip
            options.append(Option(id="cancel", label=T("ask.other_account.cancel"), payload={"action": "cancel"}))
            asked = choose(NAME, "other_account", options, acc=purse.name, lack=format_money(lack))
            asked.clarification.question = " ".join([*lines, asked.clarification.question])  # type: ignore[union-attr]
            asked.assumptions = result.assumptions
            return asked
        rest = [p for p in found if p.listed and p.acc.id != purse.acc.id and p.balance is not None]
        if rest:
            # «только если на одном счёте хватит» (q100): на других счетах тоже не хватает — названо, с остатками
            for p in rest:
                ctx.facts.money(T("label.balance", acc=p.name), p.balance, step=step, event=p.event)
            lines.append(texts.t("tz.write.short_everywhere", accounts="; ".join(f"{p.name} — {format_money(p.balance or 0)}" for p in rest)))
        lines.append(T("pay.short_next"))
        from apps.agent.tools.tz.read import credit_hint

        short = OpResult(summary_lines=lines, summary_key="answer", keep_template=True, brief=lines[0], keep_lines=len(lines))
        # не хватает на платёж — сразу под итогом подходящий кредит банка (заявку не готовим, только говорим, что можно)
        short.summary_lines[1:1] = await credit_hint(ctx, short, lack)
        short.keep_lines = len(short.summary_lines)
        short.assumptions = result.assumptions
        return short
    if purse.balance is None:
        notes.append(T("pay.balance_unknown", acc=purse.name))
        gap(result, "no_balance", acc=purse.name)
    notes.append(_account_line(found, purse, named_account, last, cp.name, args.repeat))
    await ctx.end_phase(T("pay.from_account", acc=purse.name))

    # счёт получателя: один — берём его; несколько — выбирает человек
    if chosen is None and len(variants) > 1:
        options = [
            call_option(i, _variant_label(v), NAME, **{**mine, "counterparty_id": v["counterparty_id"], "query": None})
            for i, v in enumerate(variants, start=1)
        ]  # fmt: skip
        asked = choose(NAME, "payee_account", options, counterparty=cp.name,
                       accounts=", ".join(payee_tail(v["iban"]) for v in variants))  # fmt: skip
        asked.assumptions = result.assumptions
        return asked
    chosen = chosen or variants[0]
    number = (chosen["document_ids"] or [""])[0]
    if chosen["source"] == "invoice":
        notes.append(T("pay.from_invoice", counterparty=cp.name))  # получатель из приложенного счёта
    elif not chosen["in_directory"]:
        # контрагента нет в справочнике банка: реквизиты — из прошлого платежа, и человек об этом знает
        notes.append(T("pay.from_history", counterparty=cp.name, number=number))
        assume(result, "requisites_from_document", counterparty=cp.name, number=number)
    elif chosen["source"] == "document":
        notes.append(T("pay.account_from_history", acc=payee_tail(chosen["iban"]), number=number))
    else:
        notes.append(T("pay.account_from_directory", acc=payee_tail(chosen["iban"])))
    gap(result, "no_fees")

    if target is None and not args.allow_duplicate and (twin := await same_waiting(ctx, chosen["counterparty_id"], chosen["iban"], amount, purpose)) is not None:
        # такой документ уже ждёт: показать его, новый не создавать; второй — только по явному «создать ещё один»
        status = STATUS_WORDS.get(str(getattr(twin.status, "value", twin.status)), "ждёт подписи")
        line = T("pay.duplicate", number=twin.number, amount=format_money(twin.amount or 0, twin.currency),
                 counterparty=twin.payee.name if twin.payee else cp.name,
                 purpose=(twin.fields.purpose if twin.fields else "") or "—", status=status)  # fmt: skip
        await ctx.end_phase(line)
        options = [call_option(1, T("ask.duplicate.again"), NAME, **{**mine, "counterparty_id": chosen["counterparty_id"], "query": None,
                                                                   "allow_duplicate": True, "amount": f"{amount:.2f}" if amount is not None else None}),
                   Option(id="cancel", label=T("ask.duplicate.keep"), payload={"action": "cancel"})]  # fmt: skip
        asked = choose(NAME, "duplicate", options)
        asked.clarification.question = " ".join([line, asked.clarification.question])  # type: ignore[union-attr]
        asked.view = ResponseView(link_url=f"/tz/documents/{twin.id}")
        ctx.session.resolved["duplicate_of"] = twin.id
        return asked

    limited = tuple(getattr(ctx.session, "write_limited", ()) or ())
    if limited and target is None:
        # без модели (встроенные правила) понято не всё: документ — только по нажатию, понятое — в кнопке (запись 11:45, п. 4.3)
        line = texts.t("write_guard.limited", words=", ".join(f"«{w}»" for w in limited))
        await ctx.end_phase(line, "clarification")
        options = [call_option(1, texts.t("guard.go"), NAME, **{**mine, "counterparty_id": chosen["counterparty_id"], "query": None,
                                                              "amount": f"{amount:.2f}" if amount is not None else None,
                                                              "from_account_id": purse.acc.id}),
                   Option(id="cancel", label=texts.t("guard.no"), payload={"action": "cancel"})]  # fmt: skip
        asked = OpResult(status="clarification", brief=line, clarification=Clarification(
            topic="not_understood", question=line, reason=texts.t("write_guard.why.limited"), options=options, operation=NAME))  # fmt: skip
        asked.assumptions = result.assumptions
        return asked

    # дальше — общая операция платежа: проверки, документ в банке, карточка подписи
    ctx.session.resolved["counterparty_id"] = chosen["counterparty_id"]
    ctx.session.resolved["from_account_id"] = purse.acc.id
    if args.repeat and last is not None:
        # повтор: сумма и назначение — из прошлого платежа в банке, а не из слов просьбы («повтори последний…»)
        if not args.purpose:
            ctx.session.resolved["purpose_exact"] = (purpose or last.purpose or "")[:210]
        if said is None or delta:
            ctx.session.resolved["amount"] = f"{amount:.2f}"
    draft_args = CreatePaymentDraftInput(
        counterparty_id=chosen["counterparty_id"],
        amount=f"{amount:.2f}" if amount is not None else None,
        purpose=purpose,
        from_account_id=purse.acc.id,
    )
    if target is None:
        made = await create_payment_draft(ctx, draft_args)
        if (empty := _not_filled(made.document)) is not None:
            return _empty_draft(ctx, empty, result)
    else:
        made, fixer = await _in_place(ctx, target, draft_args)
        if made.document is not None and made.document.id == target.id:
            # тот же документ: прежний не отменяется (отменять нечего), о повторе «такой же уже ждёт» — не о нём
            ctx.session.resolved["patched_in_place"] = [*ctx.session.resolved.get("patched_in_place", []), target.id]
            notes.insert(0, texts.t("tz.write.patched", number=target.number))
            if "counterparty_id" in fixer.get("changed", []) and target.payee is not None:
                notes.insert(1, texts.t("tz.write.patched_payee", old=target.payee.name))
            made.summary_lines = [x for x in made.summary_lines if f"№ {target.number}" not in x]
            made.checks = [c for c in made.checks if f"№ {target.number}" not in (c.text or "")]
    made.assumptions = [*result.assumptions, *made.assumptions]
    if made.clarification is not None and made.clarification.operation == "create_payment_draft":
        # вопрос общей операции («сколько и за что?») остаётся за этой: ответ человека вернётся сюда же, со счётом
        # получателя и счётом списания, которые уже выбраны
        made.clarification.operation = NAME
    if made.document is not None:
        doc = made.document
        # полные реквизиты — из документа, который вернул банк, а не из просьбы: их и подпишет человек
        payee = doc.payee
        what = T("pay.what", number=doc.number, amount=format_money(doc.amount or 0, doc.currency),
                 counterparty=payee.name if payee else cp.name, acc=payee_tail(payee.iban if payee else chosen["iban"]),
                 bic=(payee.bic if payee else "") or chosen["bic"])  # fmt: skip
        said_for = T("pay.purpose", purpose=doc.fields.purpose if doc.fields else (purpose or ""))
        made.summary_lines = [T("pay.ready"), what, said_for, *notes, *made.summary_lines]
        made.keep_lines = max(made.keep_lines, len(notes) + 3)
    return made


OPERATION = Operation(
    name=NAME,
    catalog_no=56,
    risk=RiskClass.DRAFT,
    input_model=PaymentInput,
    handler=tz_payment,
    description_for_model=(
        "Подготовить платёж контрагенту в банке с несколькими счетами: повторить последний платёж или новый платёж "
        "на названную сумму. Счёт получателя и счёт списания уточняет вариантами. Ничего не отправляет."
    ),
    section="payments",
    example="Повтори последний платёж Бете",
    # признак намерения узкий; в других банках операция из отбора «о чём просит человек» исключена
    # (apps/agent/core/bank_caps.py, BANK_ONLY) — там работают общие операции платежа
    intent=r"повтор\w*\s+(?:\S+\s+)?плат[её]ж|по\s+шаблону",
)
