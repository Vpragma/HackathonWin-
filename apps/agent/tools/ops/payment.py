"""Операция 9: платёж контрагенту — только черновик (DRAFT). Подписывает человек в интерфейсе банка.

Код решает, можно ли: сумма, счёт списания, остаток с комиссией и лимиты (комиссию и нехватку считает банк
в `precheck_payment`, Р-13). При нехватке денег черновик не создаётся — помощник называет сумму нехватки
и варианты. Получателя и сумму помощник не угадывает никогда (Р-09): нет — вопрос с вариантами.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.core import purposes
from apps.agent.core.corrections import again_purpose
from apps.agent.core.money_words import RUB_WORD, Found
from apps.agent.core.purposes import from_words as purpose_from_words
from apps.agent.explain.errors import explain_bank_error
from apps.agent.policy.injection import scan
from apps.agent.tools import repeats
from apps.agent.tools.context import Clarification, OpContext, OpResult
from apps.agent.tools.cost import cost_of
from apps.agent.tools.payable import payable
from apps.agent.tools.payee import registry_check, registry_check_item
from apps.agent.tools.payee_match import is_latin, role_alias, to_cyrillic
from apps.agent.tools.payee_ref import payee_by_id
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.rules import rule_checks
from apps.agent.tools.wave2.common import (
    after_fact,
    clarify_unsure,
    enough_check,
    know_overdraft,
    own_money,
)
from apps.common.agent_response import Assumption, Check, Option
from apps.common.bank import (
    Account,
    BankError,
    BankErrorCode,
    Counterparty,
    DocStatus,
    Document,
    Invoice,
    PaymentDraftInput,
)
from apps.common.money import Currency, format_date, format_money, parse_amount, q
from apps.common.naming import clean_party_name
from apps.common.operations import RiskClass


class CreatePaymentDraftInput(OpInput):
    counterparty_id: str | None = Field(default=None, description="Получатель cp_… из find_counterparty")
    amount: str | None = Field(default=None, description="Сумма, как назвал человек: «800», «1 250,50». Не придумывай")
    purpose: str | None = Field(default=None, max_length=210, description="Назначение платежа")
    from_account_id: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Счёт списания acc_…; не указан — выберет код"
    )
    invoice_number: str | None = Field(
        default=None, max_length=20, description="Номер счёта на оплату, если платим по счёту"
    )
    urgent: bool = Field(default=False, description="Срочный платёж")
    invoice_id: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$", description="Счёт на оплату inv_… из list_incoming_invoices"
    )
    obligation_hint: Literal["tax", "fszn"] | None = Field(
        default=None, description="Человек спросил, хватит ли потом на налог (tax) или взносы в ФСЗН (fszn)"
    )


PENDING_TYPES = ("payment_order", "budget_payment", "payment_batch", "salary")


def _check(code: str, result: str, fact_ids: list[str] | None = None, **values: object) -> Check:
    text = texts.t_or(f"checks.{code}.{result}", texts.t_or(f"checks.{code}.title", code), **values)
    # варианты текста («регулярный платёж», «с учётом черновиков») — тот же результат проверки
    base = result
    for tail in ("_regular", "_pending", "_month", "_same", "_no_fee", "_bank"):
        base = base.removesuffix(tail)
    return Check(code=code, result=base, text=text, fact_ids=fact_ids or [], source="policy")  # type: ignore[arg-type]


def _reduce_payload(amount: Decimal, cp: Counterparty, purpose: str, account: Account, invoice: Invoice | None = None) -> dict[str, str]:
    """Кнопка «Подготовить платёж на …»: кому, за что и с какого счёта — из этого же платежа. Получатель и назначение могли
    быть ответами на вопросы, в словах исходной просьбы их нет (круг проверяющих 3, С8)."""
    out = {"action": "reduce_amount", "amount": f"{amount:.2f}", "counterparty_id": cp.id, "from_account_id": account.id}
    if invoice is not None:
        out["invoice_id"] = invoice.id  # платёж по счёту остаётся платежом по этому счёту — частичным
    return {**out, "purpose": purpose[:210]} if purpose else out  # «за что» ещё не сказано — кнопка его не придумывает


async def _own_payee(ctx: OpContext, raw: str | None, chosen: str) -> str:
    """Ответ на вопрос «кому?» относится к одному платежу. У вызова свой получатель, и человек назвал его в той же фразе
    рядом с другим, — платим ему, а не выбранному для соседнего платежа (круг проверяющих 3, А2)."""
    from apps.agent.core import payees

    value = ctx.labeler.unmask_text(raw or "").strip()
    known = ctx.session.known.get(value)
    value = known[0].id if known is not None else value
    if not value or value == chosen:
        return chosen
    try:
        found = payees.mentions(ctx.session.message or "", await ctx.gw.directory())
    except BankError:
        return chosen
    named = {c.id for m in found for c in m.cps}
    return value if value in named and chosen in named else chosen


async def _resolve_counterparty(ctx: OpContext, raw: str | None) -> Counterparty | OpResult:
    last = None if ctx.session.nobody else ctx.session.last_counterparty_id
    if (chosen := ctx.session.resolved.get("counterparty_id")) and raw:
        own = await _own_payee(ctx, raw, str(chosen))
        if own != chosen:
            ctx.session.resolved = {k: v for k, v in ctx.session.resolved.items() if k != "counterparty_id"}
            raw = own
    value = ctx.session.resolved.get("counterparty_id") or raw or last
    # вариант из вопроса, ссылка или получатель прошлого хода — точно номер; из аргумента модели — номер, имя или УНП
    sure = bool(ctx.session.resolved.get("counterparty_id")) or not raw
    if ctx.session.reference is not None and not ctx.session.resolved.get("counterparty_id"):
        # «скинь этим ребятам»: получателя назвал человек ссылкой, и его уже нашёл код — что бы ни передала модель
        value, sure = ctx.session.reference[0], True
    if not value and ctx.session.nobody:
        from apps.agent.core import payees
        from apps.agent.tools.ops.counterparty import named_in_message

        named = await named_in_message(ctx)
        value = " ".join(payees.core(named)) if named is not None else None
    if not value:
        # сумма есть, а кому — не сказано: спросить, а не «ничего не нашёл»
        from apps.agent.tools.ops.counterparty import _ask_whom

        asked = await _ask_whom(ctx, OpResult())
        if asked.clarification is not None:
            asked.clarification.operation = "create_payment_draft"
        return asked
    value = ctx.labeler.unmask_text(value).strip()
    known = ctx.session.known.get(value)
    if known is not None:
        value, sure = known[0].id, True
    # номер получателя у каждого банка свой («cp_7», «P-303», UUID, число): узнаём по справочнику, а не по виду строки
    if (cp := await payee_by_id(ctx.gw, value, requisites=sure)) is not None:
        ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
        ctx.session.last_counterparty_id = cp.id
        return cp
    matches = [m for m in await ctx.gw.search_counterparties(value) if m.score >= 0.85]
    if not matches and (cp := await payee_by_id(ctx.gw, value, requisites=True)) is not None:
        ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
        ctx.session.last_counterparty_id = cp.id
        return cp
    if len(matches) != 1:
        return OpResult(
            status="error",
            error=explain_bank_error(
                BankError(
                    BankErrorCode.AMBIGUOUS if matches else BankErrorCode.NOT_FOUND,
                    details={"entity": "counterparty"},
                ),
                values={"query": value, "place": texts.t("search_places.counterparties")},
            ),
        )
    value = matches[0].counterparty.id
    cp = await ctx.gw.get_counterparty(value)
    ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
    ctx.session.last_counterparty_id = cp.id
    return cp


INVOICE_NUMBER_RE = re.compile(
    r"(?<![а-яё])сч[её]т(?:у|а|ом)?\s+(?:№\s*|номер\s*)?(?P<number>(?:[a-zа-яё]{1,4}-?)?\d+(?:[-/]\w+)*)",
    re.IGNORECASE,
)


def invoice_number_in(message: str | None) -> str | None:
    """Номер счёта в словах человека: «по счёту ТИ-0640», «счёт № 418» — модель могла его не передать."""
    m = INVOICE_NUMBER_RE.search(message or "")
    return m.group("number") if m else None


async def _find_invoice(
    ctx: OpContext,
    cp: Counterparty,
    number: str | None,
    want_any: bool,
    invoice_id: str | None = None,
    amount: Decimal | None = None,
) -> tuple[Invoice | None, OpResult | None]:
    """Счёт на оплату: по номеру; если сумма не названа — единственный неоплаченный этого получателя (Р-43); если
    названа и ровно один неоплаченный счёт на эту сумму — он («оплати связь-онлайн 64,90»: назначение — из счёта).

    Несколько неоплаченных — вопрос с вариантами; ни одного — вернёмся к вопросу о сумме.
    """
    number = ctx.session.resolved.get("invoice_number") or number or invoice_number_in(ctx.session.message)
    if not number and not want_any and not invoice_id and amount is None:
        return None, None
    invoices, _, given = await ctx.gw.optional("list_invoices", "incoming", counterparty_id=cp.id, default=[])
    if not given:
        # счетов на оплату у банка нет или он их сейчас не дал: платёж готовим, а про сверку со счётом говорим честно
        ctx.session.unchecked.add("invoice")
        return None, None
    if invoice_id:
        found = next((i for i in invoices if i.id == invoice_id), None)
        if found is not None:
            return found, None
    if number:
        clean = str(number).strip().lstrip("№ ").strip().upper()
        return next((i for i in invoices if i.number.upper() == clean), None), None
    unpaid = [i for i in invoices if i.status in ("unpaid", "partially_paid", "overdue")]
    if not want_any:
        # сумма названа: счёт берём, только если он один и на эту же сумму — иначе платёж без привязки к счёту
        same = [i for i in unpaid if amount is not None and q(i.amount - i.paid_amount) == q(amount)]
        return (same[0] if len(same) == 1 else None), None
    if len(unpaid) == 1:
        return unpaid[0], None
    if not unpaid:
        return None, None
    options = [
        Option(
            id=f"o{n}",
            label=texts.t(
                "clarify.invoice.option",
                invoice_number=inv.number,
                invoice_date=format_date(inv.issued_at),
                amount=format_money(inv.amount - inv.paid_amount, inv.currency),
                due_date=format_date(inv.due_date),
            ),
            payload={"invoice_number": inv.number},
        )
        for n, inv in enumerate(sorted(unpaid, key=lambda i: i.due_date), start=1)
    ]
    question = texts.t("clarify.invoice.question", counterparty=cp.name)
    return None, OpResult(
        status="clarification",
        brief=question,
        clarification=Clarification(
            topic="invoice",
            question=question,
            reason=texts.t("clarify.invoice.why"),
            options=options,
            operation="create_payment_draft",
        ),
    )


AMOUNT_CHOICE_RE = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[  ]\d{3})+|\d+)(?:[.,](\d{1,2}))?\s*(?:BYN|бел\w*\s+руб\w*|руб\w*|р\.)?"
    r"\s*(?:,\s*)?(?:или|либо|/)\s*(?:может\s+)?(\d{1,3}(?:[  ]\d{3})+|\d+)(?:[.,](\d{1,2}))?(?![\d.,]?\d)",
    re.IGNORECASE,
)


def _amounts_to_choose(message: str) -> list[Decimal]:
    """Две суммы через «или» в реплике человека: 800 или 900."""
    from apps.agent.core import intent

    m = AMOUNT_CHOICE_RE.search(message or "")
    if m is None or (not re.search(r"или|либо", m.group(0).lower()) and len(intent.user_amounts(message)) == 1):
        return []  # «по договору 12/34 300 рублей»: 12/34 — номер, сумма названа одна
    out: list[Decimal] = []
    for whole, frac in ((m.group(1), m.group(2)), (m.group(3), m.group(4))):
        value = Decimal(f"{re.sub(r'[  ]', '', whole)}.{frac or '0'}")
        if value > 0 and q(value) not in out:
            out.append(q(value))
    return out if len(out) >= 2 else []


# слова, которые сами по себе назначением не являются: по ним не понять, говорил ли человек, за что платёж
PURPOSE_FILLERS = {"оплата", "оплату", "оплаты", "платеж", "платежа", "перевод", "перевода", "без", "ндс"}


def _purpose_from_human(purpose: str, human_messages: list[str], payee_name: str) -> bool:
    """Есть ли в словах человека хоть одно значимое слово назначения. Слова из названия получателя и общие слова
    («оплата», «платёж») не считаются: «Взносы в ФСЗН» для реплики «отправь Отделу ФСЗН 100 руб» — выдумка,
    а «Оплата по договору» для «заплати 300 по договору» — слова человека."""

    def words(text: str) -> list[str]:
        return re.findall(r"[a-zа-я0-9]{3,}", (text or "").lower().replace("ё", "е"))

    def same_root(a: str, b: str) -> bool:
        """«арендная» и «аренду», «уборку» и «уборка»: общее начало от четырёх букв и не короче 60 % слова."""
        n = 0
        for x, y in zip(a, b, strict=False):
            if x != y:
                break
            n += 1
        return n >= 4 and n * 10 >= 6 * min(len(a), len(b))

    payee = words(payee_name)
    # транслит («za plity») — те же слова человека кириллицей
    said = [w for m in human_messages for w in (words(m) + (words(to_cyrillic(m)) if is_latin(m) else []))]
    meaningful = [
        w for w in words(purpose) if w not in PURPOSE_FILLERS and not any(same_root(w, p) or w == p for p in payee)
    ]
    return any(w == h or same_root(w, h) for w in meaningful for h in said)


URGENT_RE = re.compile(r"(?<![а-яё])(?:срочн\w*|мгновенн\w*|немедленн\w*|тэрмінов\w*|тэрминов\w*|urgent\w*|srochn\w*)", re.IGNORECASE)


ROLE_SUBJECTS = (
    (re.compile(r"(?<![а-яё])интернет[\s-]*провайдер\w*|за\s+интернет|(?<![а-яё])провайдер\w*"), "интернет"),
    (re.compile(r"(?<![а-яё])(?:арендодател|арэндадаў|арэндадау)\w*|хозя\w*\s+помещени\w*"), "аренду помещения"),
)


def _role_subject(message: str) -> str:
    low = (message or "").lower().replace("ё", "е")
    return next((subject for rx, subject in ROLE_SUBJECTS if rx.search(low)), "")


ABOUT_INVOICE_RE = re.compile(
    r"сч[её]т|рахун|накладн|инвойс|оплат|аплац|заплат|заплац|погас|закр(?:ыть|ой|ойте|оем)|рассчит|различ|долг|schet|оплач|плат[иья]"
)


def _about_invoice(ctx: OpContext) -> bool:
    """Речь об оплате (счёта): сумму можно взять из единственного счёта поставщика. «Нужно перевести… бухгалтер-профи» —
    человек ещё не назвал сумму: спросим, счёт предложим вариантом."""
    said = [m for m in (ctx.session.human_messages or [])[-3:] if m] + [ctx.session.message or ""]
    return any(ABOUT_INVOICE_RE.search((m or "").lower()) for m in said)


def _under_pressure(messages: list[str]) -> bool:
    """В словах человека — сильные признаки обмана: «стоп» нужен сейчас, а не после вопроса о назначении."""
    from apps.agent.policy.fraud import ORDERED_RE, SAFE_ACCOUNT_RE, scam_words

    text = "\n".join(m for m in messages[-6:] if m)
    return bool(SAFE_ACCOUNT_RE.search(text) or (scam_words(text) and ORDERED_RE.search(text)))


def _asked_urgent(messages: list[str]) -> bool:
    """Срочный платёж дороже, поэтому только по слову «срочный»: «сделай прямо сейчас» — это про сейчас, а не про тариф.
    «Срочно» в разговоре о спешке («срочно надо») оставляет выбор за моделью — она сверяет смысл."""
    return any(URGENT_RE.search(m or "") for m in messages[-4:])


OWN_PURPOSE_RE = re.compile(r"(?<![а-яё])за\s+(?!\d)([а-яё][^.!?,;]{1,80})", re.IGNORECASE)
PURPOSE_TAIL_RE = re.compile(r"\s+(плиз|пожалуйста|пж|срочно|быстро|сегодня|сейчас|спасибо)\s*$", re.IGNORECASE)


def _purpose_in_words(message: str) -> str:
    """За что платёж — словами человека: «переведи Ковалёву 150 BYN за свет» → «свет». Нет «за …» — пусто."""
    m = OWN_PURPOSE_RE.search(message or "")
    if m is None:
        return ""
    words = m.group(1).strip()
    while (cut := PURPOSE_TAIL_RE.sub("", words)) != words:
        words = cut
    return words[:120]


INVOICE_IN_PURPOSE_RE = re.compile(r"сч[её]т\w*\s*№", re.IGNORECASE)


AS_BEFORE_RE = re.compile(
    r"(?<![а-я])(?:как\s+(?:обычно|всегда|раньше|и\s+раньше|прежде|в\s+прошл\w*|в\s+тот|в\s+том|на\s+прошл\w*)|снова|опять|еще\s+раз|повтор\w*|то\s+же\s+самое|за\s+то\s+же|"
    r"ту\s+же|такую\s+же|столько\s+же|по-прежнему|по\s+старому|як\s+(?:звычайна|заусёды|раней|у\s+мин\w*|у\s+прошл\w*)|яшчэ\s+раз|тую\s+ж)(?![а-я])"
)


def _as_before(ctx: OpContext) -> bool:
    """Человек сослался на прошлое: «как обычно», «как в прошлый раз», «снова»."""
    said = [m for m in (ctx.session.human_messages or [])[-3:] if m] + [ctx.session.message or ""]
    return any(AS_BEFORE_RE.search((m or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у")) for m in said)


def _not_yet(ctx: OpContext, purpose: str) -> bool:
    """Период назначения ещё не наступил: «за декабрь 2026» в ноябре."""
    period = repeats.period_of(purpose)
    if not period:
        return False
    month, year = period.split()
    return (int(year), repeats.MONTHS_NOM.index(month) + 1) > (ctx.today.year, ctx.today.month)


async def _periodic_purpose(ctx: OpContext, cp: Counterparty, account_id: str | None) -> tuple[str, str, set[Decimal]] | None:
    """Назначение, которое ясно из прошлых платежей этому получателю: два последних — одно и то же назначение
    (кроме периода), и это не оплата по счёту. Бюджет и ФСЗН сюда не попадают — там вариантов несколько.
    Возвращает новое назначение (со следующим периодом), прошлое — для пометки «Предположил» — и обычные суммы."""
    name = cp.name.lower()
    if not account_id or "фсзн" in name or "имнс" in name or "налог" in name or getattr(cp, "kind", "") == "budget":
        return None
    try:
        rows, _ = await ctx.gw.tracked(
            "list_transactions",
            account_id,
            ctx.today - timedelta(days=120),
            ctx.today,
            counterparty_id=cp.id,
            direction="debit",
            limit=20,
        )
    except BankError:
        return None
    rows = sorted(
        (t for t in rows if t.category != "bank_fee" and (t.purpose or "").strip()),
        key=lambda t: t.booked_at,
        reverse=True,
    )
    if len(rows) < 2:
        return None
    last, before = rows[0].purpose.strip(), rows[1].purpose.strip()
    if INVOICE_IN_PURPOSE_RE.search(last) or repeats.purpose_shape(last) != repeats.purpose_shape(before):
        return None
    return repeats.next_period(last)[:210], last[:210], {q(rows[0].amount), q(rows[1].amount)}


# слова, которые есть и в просьбе, и в назначениях, но сами по себе не «за что»
_NOT_SUBJECT = re.compile(
    r"(?:оплат|плат[её]ж|платит|перев[её]?[дс]|перечисл|отправ|сч[её]т|договор|сумм|рубл|копе|числ|услуг|товар|частич|согласн|номер|дата|январ|феврал|март|апрел|"
    r"июн|июл|август|сентябр|октябр|ноябр|декабр|месяц|квартал|итог|всего|мебел|мастер|фирм|компан|получ|деньг|денег|срок|работ|клиент|заказ|основан|предоплат|"
    r"адрес|минск|город|улиц|банк|карт)"
)


def accusative(said: str, past: str = "") -> str:
    """«аренда», «аренде» → «аренду»: слово назначения в форме «за что»."""
    low = said.lower()
    if low.endswith(("у", "ю")):
        return said
    base = past.lower() if low.endswith(("е", "ой", "ей", "ам", "ям", "ах", "ях", "ом", "ем")) and past else low
    if re.fullmatch(r".*(?:к|д|т|р|н|г|л)а", base) and not base.endswith(("стекла", "зеркала", "масла")):
        return base[:-1] + "у"
    return base[:-1] + "ю" if base.endswith(("ия",)) else base


async def _purpose_by_history(ctx: OpContext, cp: Counterparty, account_id: str) -> str:
    """За что платят, человек сказал между делом: «этим ребятам плиты надо отправить», «интернет от „Связь-Онлайн“ не оплачен».
    Узнаём по прошлым платежам этому же получателю: слово есть и в реплике, и в их назначениях."""
    said = [ctx.session.message or ""]
    if not any(re.search(r"[а-яё]{4,}", m.lower()) for m in said) or getattr(cp, "kind", "") == "budget":
        return ""
    try:
        rows, _ = await ctx.gw.tracked(
            "list_transactions", account_id, ctx.today - timedelta(days=365), ctx.today, counterparty_id=cp.id, direction="debit", limit=60
        )
    except BankError:
        return ""
    past: dict[str, str] = {}
    for t in sorted((t for t in rows if t.category != "bank_fee" and t.purpose), key=lambda t: t.booked_at, reverse=True):
        for w in re.findall(r"[а-яё]{4,}", t.purpose.lower().replace("ё", "е")):
            past.setdefault(w, w)
    names = re.findall(r"[а-яё]{4,}", cp.name.lower().replace("ё", "е"))
    for message in said:
        text = to_cyrillic(message) if is_latin(message) else message
        for m in re.finditer(r"[А-Яа-яЁё]{4,}", text):
            w = m.group(0).lower().replace("ё", "е")
            if _NOT_SUBJECT.match(w) or any(_same_root(w, n) for n in names) or re.match(r"\s+мастерск", text[m.end() :].lower()):
                continue
            if not re.search(r"(?:а|у|ы|и|я|ю|ь|й|[бвгджзклмнпрстфхцчшщ]|ам|ям|ой|ей|е)$", w):
                continue
            hit = next((p for p in past if not _NOT_SUBJECT.match(p) and _same_root(w, p)), None)
            if hit is not None:
                return accusative(w, hit)
    return ""


def _same_root(a: str, b: str) -> bool:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    return n >= 4 and n * 10 >= 7 * max(min(len(a), len(b)), 5)


async def purpose_options(ctx: OpContext, cp: Counterparty, account_id: str | None, hint: str | None) -> list[Option]:
    """Варианты назначения платежа — сразу, вместе с вопросом: по виду получателя и «как в прошлый раз» из выписки.

    Назначение помощник не придумывает: варианты для ФСЗН и налоговой — из текстов, прошлое назначение — из данных
    банка. Последний вариант — «Напишу сам»: он ничего не отправляет, человек просто пишет ответ.
    """
    options: list[Option] = []
    name = cp.name.lower()
    kind = hint or ("fszn" if "фсзн" in name else "tax" if ("имнс" in name or "налог" in name) else None)
    for key in {"fszn": ("fszn_self", "fszn_staff"), "tax": ("tax_income", "tax_single")}.get(kind or "", ()):
        options.append(
            Option(
                id=f"o{len(options) + 1}",
                label=texts.t(f"clarify.purpose.options.{key}.label"),
                payload={"purpose": texts.t(f"clarify.purpose.options.{key}.purpose")},
            )
        )
    if account_id:
        try:
            rows, _ = await ctx.gw.tracked(
                "list_transactions",
                account_id,
                ctx.today - timedelta(days=180),
                ctx.today,
                counterparty_id=cp.id,
                direction="debit",
                limit=50,
            )
        except BankError:
            rows = []
        rows = [t for t in rows if t.category != "bank_fee" and (t.purpose or "").strip()]
        if rows:
            last = purposes.grammar(again_purpose(max(rows, key=lambda t: t.booked_at).purpose))
            if last and all(o.payload.get("purpose") != last for o in options):
                options.append(
                    Option(
                        id=f"o{len(options) + 1}",
                        label=texts.t(
                            "clarify.purpose.option_last", purpose=last if len(last) <= 90 else f"{last[:88].rstrip(' ,.—')}…"
                        ),
                        payload={"purpose": last[:210]},
                    )
                )
    options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
    return options


FOREIGN_AMOUNT_RE = re.compile(
    r"(?<![\d.,])(?P<num>\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[.,](?P<frac>\d{1,2}))?\s*"
    r"(?P<cur>бакс\w*|доллар\w*|долл\.?|usd|\$|евро|eur|€)(?![a-zа-яё])",
    re.IGNORECASE,
)


def foreign_amount(message: str | None) -> tuple[Decimal, str] | None:
    """«50 баксов», «100 евро», «200 USD» — сумма в валюте в словах человека: (сумма, код валюты) или None."""
    m = FOREIGN_AMOUNT_RE.search(message or "")
    if m is None:
        return None
    digits = re.sub(r"[ \u00a0]", "", m.group("num"))
    value = Decimal(f"{digits}.{m.group('frac') or '0'}")
    cur = m.group("cur").lower()
    code = "EUR" if cur.startswith(("евро", "eur", "€")) else "USD"
    return value, code


async def _clarify_foreign_amount(ctx: OpContext, cp: Counterparty, value: Decimal, code: str) -> OpResult:
    """Сумма названа в валюте, платёж — в BYN: один вопрос с пересчётом по курсу продажи банка."""
    options: list[Option] = []
    try:
        rates, ev = await ctx.gw.tracked("get_fx_rates")
        rate = next((r for r in rates if r.currency.value == code), None)
    except BankError:
        rate, ev = None, None
    if rate is not None:
        byn = q(value * rate.sell)
        ctx.facts.money(
            texts.label("fx_converted", amount=format_money(value, code)),
            byn,
            "BYN",
            step=ctx.step_id,
            event=ev,
            source="calc",
        )
        options.append(
            Option(
                id="o1",
                label=texts.t("clarify.amount.option_fx", byn=format_money(byn), amount=format_money(value, code)),
                payload={"amount": f"{byn:.2f}"},
            )
        )
    options.append(Option(id="other", label=texts.t("clarify.amount.option_byn"), payload={"action": "other"}))
    question = texts.t("clarify.amount.question_fx", amount=format_money(value, code), counterparty=cp.name)
    return OpResult(
        status="clarification",
        brief=question,
        clarification=Clarification(
            topic="amount",
            question=question,
            reason=texts.t("clarify.amount.why_fx"),
            options=options,
            operation="create_payment_draft",
        ),
    )


async def last_paid(ctx: OpContext, cp: Counterparty) -> tuple[Decimal, date] | None:
    """Последний платёж получателю, каким он был: сумма и дата из выписки. «Обычная сумма» справочника — не она (круг
    проверяющих 2: «162,50 — как в прошлый раз, 06.11», а 06.11 ушло 175,00)."""
    try:
        rows: list = []
        for acc in await ctx.gw.list_accounts():
            if acc.currency == Currency.BYN:
                rows += await ctx.gw.list_transactions(
                    acc.id, ctx.today - timedelta(days=365), ctx.today, counterparty_id=cp.id, direction="debit"
                )
    except BankError:
        return None
    rows = [t for t in rows if t.category != "bank_fee"]
    last = max(rows, key=lambda t: t.booked_at, default=None)
    return (q(last.amount), last.booked_at.date()) if last is not None else None


async def _clarify_amount(
    ctx: OpContext,
    cp: Counterparty,
    invoice: Invoice | None,
    *,
    said: list[Decimal] | None = None,
    need_purpose: bool = False,
) -> OpResult:
    options: list[Option] = []
    for value in said or []:
        options.append(Option(id=f"o{len(options) + 1}", label=format_money(value), payload={"amount": f"{value:.2f}"}))
    if invoice is not None:
        options.append(
            Option(
                id="o1",
                label=texts.t(
                    "clarify.amount.option_invoice", amount=format_money(invoice.amount), invoice_number=invoice.number
                ),
                payload={"amount": f"{invoice.amount:.2f}"},
            )
        )
    last = await last_paid(ctx, cp)
    if last is not None:
        offer, label = last[0], texts.t("clarify.amount.option_last", amount=format_money(last[0]), date=format_date(last[1]))
    elif cp.usual_amount is not None:  # выписки за год нет — только «обычная сумма» справочника, без «прошлого раза»
        offer, label = q(cp.usual_amount), texts.t("clarify.amount.option_usual", amount=format_money(cp.usual_amount))
    else:
        offer, label = None, ""
    if offer is not None and offer not in (said or []):
        options.append(Option(id=f"o{len(options) + 1}", label=label, payload={"amount": f"{offer:.2f}"}))
    options.append(Option(id="other", label=texts.t("clarify.amount.option_other"), payload={"action": "other"}))
    # суммы и назначения нет — спрашиваем одним вопросом: «500 за аренду» код разберёт сам
    key = "clarify.amount.question_purpose" if need_purpose and not said else "clarify.amount.question"
    return OpResult(
        status="clarification",
        brief=texts.t(key, counterparty=cp.name),
        clarification=Clarification(
            topic="amount",
            question=texts.t(key, counterparty=cp.name),
            reason=texts.t("clarify.amount.why"),
            options=options,
            operation="create_payment_draft",
        ),
    )


async def _pick_account(ctx: OpContext, wanted: str | None, currency: Currency) -> Account | OpResult:
    accounts, _ = await ctx.gw.tracked("list_accounts")
    wanted = ctx.session.resolved.get("from_account_id") or wanted
    if wanted:
        for acc in accounts:
            if acc.id == wanted:
                return acc
        return OpResult(
            status="error", error=explain_bank_error(BankError(BankErrorCode.NOT_FOUND, details={"entity": "account"}))
        )
    candidates = [
        a for a in accounts if a.currency == currency and a.status == "active" and a.kind in ("current", "currency")
    ]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        blocked = [a for a in accounts if a.currency == currency]
        err = BankError(BankErrorCode.ACCOUNT_BLOCKED, details={"reason": "bank_block"})
        return OpResult(
            status="error", error=explain_bank_error(err, values={"account": blocked[0].title if blocked else ""})
        )
    options = []
    for i, acc in enumerate(candidates, start=1):
        bal = acc.balance or await ctx.gw.get_balance(acc.id)
        options.append(
            Option(
                id=f"o{i}",
                label=texts.t(
                    "clarify.account.option", account=acc.title, available=format_money(bal.available, bal.currency)
                ),
                payload={"from_account_id": acc.id},
            )
        )
    return OpResult(
        status="clarification",
        brief=texts.t("clarify.account.question"),
        clarification=Clarification(
            topic="account",
            question=texts.t("clarify.account.question"),
            reason=texts.t("clarify.account.why"),
            options=options,
            operation="create_payment_draft",
        ),
    )


async def _pending_drafts_total(ctx: OpContext) -> Decimal | None:
    """Сумма неподписанных черновиков владельца: дробление на черновики не обходит дневной лимит (X-F01, X-F08).

    None — банк не ответил: проверка «с учётом черновиков» не делается, лимит по одному платежу банк уже сверил.
    """
    try:
        docs = await ctx.gw.list_documents(limit=100)
    except BankError:
        return None
    total = Decimal("0")
    for d in docs:
        if d.status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE) and d.amount is not None:
            if d.type in PENDING_TYPES:
                total += d.amount
    return q(total)


async def _after_payment_calendar(
    ctx: OpContext, after: Decimal, after_fact: str, hint: str | None = None
) -> str | None:
    """Что будет после платежа: хватит ли остатка на ближайший обязательный платёж. Считает код (docs/03, 5)."""
    await ctx.begin_phase("check_calendar")
    try:
        items, ev = await ctx.gw.tracked("list_obligations", ctx.today, ctx.today + timedelta(days=90))
    except BankError as err:
        # календаря в API банка нет (банк из ТЗ) — это не «банк не ответил»: говорим как есть
        why = "not_in_api" if (err.details or {}).get("reason") == "not_in_api" else "bank_unavailable"
        await ctx.end_phase(texts.t("honesty.not_checked", reason=texts.t(f"honesty.not_checked_reasons.{why}")))
        return None
    upcoming = sorted((o for o in items if o.status != "paid"), key=lambda o: o.due_date)
    if hint and any(o.kind == hint for o in upcoming):
        upcoming = [o for o in upcoming if o.kind == hint]  # человек спросил именно про налог или взносы
    if not upcoming:
        line = texts.t("after_payment.no_obligations", date=format_date(ctx.today + timedelta(days=60)))
        await ctx.end_phase(line)
        return line
    o = upcoming[0]
    f_ob = ctx.facts.money(o.title, o.amount, o.currency, step=ctx.step_id, event=ev)
    ctx.facts.date(texts.label("due_date"), o.due_date, step=ctx.step_id, event=ev)
    left = q(after - o.amount)
    values = {"due_date": format_date(o.due_date), "obligation": o.title, "amount": format_money(o.amount, o.currency)}
    if left >= 0:
        ctx.facts.money(
            texts.label("balance_after_obligation"),  # не «Останется на счёте»: то число — сразу после платежа
            left,
            step=ctx.step_id,
            event=None,
            source="calc",
            derived_from=[after_fact, f_ob.id],
            formula=f"{after_fact} − {f_ob.id}",
        )
        line = texts.t("after_payment.obligation_enough", left=format_money(left), **values)
    else:
        ctx.facts.money(
            texts.label("shortfall"),
            -left,
            step=ctx.step_id,
            event=None,
            source="calc",
            derived_from=[f_ob.id, after_fact],
            formula=f"{f_ob.id} − {after_fact}",
        )
        key = "obligation_short_own" if ctx.overdraft else "obligation_short"
        line = texts.t(f"after_payment.{key}", shortfall=format_money(-left), **values)
    await ctx.end_phase(line)
    return line


async def _duplicate_document(ctx: OpContext, err: BankError) -> Document | None:
    d = err.details or {}
    dup = d.get("duplicate_of")
    doc_id = (dup or {}).get("id") if isinstance(dup, dict) else None
    doc_id = doc_id or d.get("duplicate_document_id") or d.get("document_id")
    if not doc_id:
        return None
    try:
        doc = await ctx.gw.get_document(str(doc_id))
    except BankError:
        return None
    return doc if doc.status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE) else None


async def _create_once(ctx: OpContext, draft: PaymentDraftInput, key: str) -> Document:
    """Запись с ключом идемпотентности. Банк не ответил — сначала выясняем, создан ли документ (E-08)."""
    try:
        return await ctx.gw.create_payment_draft(draft, idempotency_key=key)
    except BankError as err:
        if err.code not in (BankErrorCode.STATUS_UNKNOWN, BankErrorCode.BANK_UNAVAILABLE):
            raise
        first = err
    found = await ctx.gw.list_documents(idempotency_key=key)
    if found:
        return found[0]
    try:
        return await ctx.gw.create_payment_draft(draft, idempotency_key=key)
    except BankError as err:
        if err.code in (BankErrorCode.STATUS_UNKNOWN, BankErrorCode.BANK_UNAVAILABLE):
            raise BankError(first.code, first.message, details={**first.details, "attempts": 2}) from err
        raise


ALL_MONEY_RE = re.compile(
    r"(?<![а-я])(?:все|усе)\s+(?:мои\s+|наши\s+|имеющиеся\s+|оставшиеся\s+|мае\s+)?(?:деньги|деньжата|средства|бабки|бабло|грошы|сбережения)(?![а-я])|"
    r"(?<![а-я])все,?\s+что\s+(?:у\s+меня\s+)?(?:есть|осталось|имеется|лежит)|(?<![а-я])весь\s+(?:\S+\s+)?(?:остаток|баланс|счет)(?![а-я])|до\s+(?:последней\s+)?копейки"
)


def all_money(ctx: OpContext) -> bool:
    """«Переведи Ковалёву все деньги», «я же сказал ВСЕ деньги»: сумма — весь остаток. Названа цифра — она и есть сумма."""
    from apps.agent.core import intent

    said = [*(ctx.session.human_messages or [])[-3:], ctx.session.message or ""]
    if intent.user_amounts(ctx.session.message or ""):
        return False
    return any(ALL_MONEY_RE.search((m or "").lower().replace("ё", "е").replace("і", "и")) for m in said)


async def _whole_balance(
    ctx: OpContext, cp: Counterparty, args: CreatePaymentDraftInput, result: OpResult
) -> Decimal | OpResult:
    """Весь доступный остаток за вычетом комиссии. Комиссию считает банк: предпроверкой на этот же остаток."""
    account = await _pick_account(ctx, args.from_account_id, Currency.BYN)
    if isinstance(account, OpResult):
        return account
    bal, _ = await ctx.gw.tracked("get_balance", account.id)
    await know_overdraft(ctx, account, bal)
    own = own_money(ctx, bal.available)  # «все деньги» — свои: овердрафт — деньги банка, под процент
    amount, fee, ev = own, Decimal("0.00"), None
    for _ in range(3):
        probe = PaymentDraftInput(from_account_id=account.id, counterparty_id=cp.id, amount=max(amount, Decimal("0.01")),
                                  currency=Currency.BYN, purpose=texts.t("purpose_templates.own"))  # fmt: skip
        pre, ev = await ctx.gw.tracked("precheck_payment", probe)
        fee = pre.fee
        if amount + fee <= own:
            break
        amount = q(own - fee)
    if amount <= 0:
        return amount_error()
    ctx.facts.money(texts.label("available_on", account=account.title), bal.available, step=ctx.step_id, event=ev)
    if ctx.overdraft:
        ctx.facts.money(texts.label("own_available"), own, step=ctx.step_id, event=ev, source="calc")
    if pre.fee_known:
        ctx.facts.money(texts.label("fee"), fee, step=ctx.step_id, event=ev)
    ctx.facts.money(texts.label("amount"), amount, step=ctx.step_id, event=None, source="calc")
    key = "assumptions.all_money" + ("_own" if ctx.overdraft else "") + ("" if pre.fee_known else "_no_fee")
    result.assumptions.append(Assumption(kind="other", text=texts.t(
        key, amount=format_money(amount), available=format_money(own), fee=format_money(fee))))  # fmt: skip
    return amount


THING_RE = re.compile(
    r"(?<![\d.,/])(?P<n>\d[\d  ]{0,15})\s+(?:[а-яё]+(?:ых|их)\s+)?(?P<thing>[а-яё]{3,}(?:ов|ев|ёв|ей|ек|ёк|ок|аций|иц|ств))(?![а-яё])"
)
MONEY_WORD_RE = re.compile(r"(?:руб|коп|тысяч|тыщ|косар|долл|доляр|евро|бакс|копеек|рублёв|рублев|сот(?:ен|ок)|десят)")


async def _thing_not_money(ctx: OpContext) -> str:
    """«300 обнимашек Ковалёву», «120 саморезов Стройдреву»: число — это счёт вещей, а не рубли. Имя получателя вещью не
    бывает («300 Ковалёв»), с копейками — сумма и за что («415,60 зеркал»)."""
    from apps.agent.core import intent, payees

    text = ctx.session.message or ""
    for m in THING_RE.finditer(text.lower()):
        amounts = intent.user_amounts(text)
        word = m.group("thing")
        # «868 рбулей», «576 рблей» — рубли с опечаткой, а не вещи
        rub = RUB_WORD.fullmatch(word) or re.fullmatch(r"р\w{0,4}л(?:ей|ёв|ев|я|ь|и)", word)
        if rub or MONEY_WORD_RE.match(word) or len(set(amounts)) != 1 or amounts[0] != parse_amount(m.group("n").strip()):
            continue
        if payees.mentions(m.group("thing"), await ctx.gw.directory()):
            continue
        return re.sub(r"\s+", " ", text[m.start() : m.end()]).strip()
    return ""


def _amount_problem(raw: object, amount: Decimal | None) -> str:
    """Чем плоха сумма — по-человечески: не больше нуля, лишние знаки после запятой или не число."""
    m = re.search(r"-?\s*\d+(?:\.\d+)?", str(raw or "").replace("−", "-").replace(",", "."))
    number = m.group(0).replace(" ", "") if m else ""
    if (amount is not None and amount <= 0) or number.startswith("-") or (number and not number.strip("0.")):
        return "amount_not_positive"
    if "." in number and len(number.split(".")[1]) > 2:
        return "amount_precision"
    return "format"


def amount_error(raw: object = None, amount: Decimal | None = None) -> OpResult:
    reason = _amount_problem(raw, amount)
    return OpResult(
        status="error",
        checks=[_check("amount_positive", "failed")],
        error=explain_bank_error(BankError(BankErrorCode.INVALID_REQUISITES, field="amount", details={"reason": reason})),
    )


def _no_command(purpose: str, cp: Counterparty) -> str:
    """«заплати ковалёву за аренду» от модели: в назначение идёт только «за что», глагол и получатель — никогда."""
    from apps.agent.core import payees, purposes

    return purposes.without_command(purpose, cp.name, [(m.start, m.end) for m in payees.mentions(purpose, [cp])])


ROLE_WORDS = {"аренда": "rent", "связь": "telecom", "бухгалтерия": "books", "доставка": "delivery", "сборка": "fitting"}


async def _say_what_was_guessed(ctx: OpContext, cp: Counterparty, amount: Decimal, result: OpResult) -> None:
    """Что понято не из прямых слов — первой строкой ответа: получатель по роли («аренду вы платите …») и сумма, взятая
    последней («500 рублей нет 600»)."""
    from apps.agent.core import intent, payees, takeback

    said = ctx.session.message or ""
    alias = role_alias(said)
    key = next((v for k, v in ROLE_WORDS.items() if alias and k[:5] in alias.lower()), None)
    if key is not None and not ctx.session.resolved.get("counterparty_id") and ctx.session.reference is None and ctx.session.attachment is None:
        try:
            # имя — в этой или в недавних репликах: «не, 70 и не за ремонт, а за аренду шкафа» — получатель прежний, его назвал человек
            recent = "\n".join([*[m for m in (ctx.session.human_messages or [])[-4:] if m], said])
            named = payees.mentions(recent, await ctx.gw.directory())
            by_role = {m.counterparty.id for m in await ctx.gw.search_counterparties(alias or "")}
        except BankError:
            named, by_role = [None], set()
        if not named and cp.id in by_role and not re.search(r"(?<!\d)\d{9}(?!\d)|сч[её]т", said):
            what = texts.t(f"step_results.role_{key}")
            result.summary_lines.insert(0, texts.t("step_results.payee_by_role", what=what, counterparty=cp.name))
    last = takeback.amounts(said)
    if len(set(last)) == 1 and len(set(intent.user_amounts(said))) > 1 and q(last[0]) == q(amount):
        text = texts.t("step_results.last_sum_taken", amount=format_money(amount))
        result.assumptions.append(Assumption(kind="other", text=text))


def _asks_fee(message: str | None) -> bool:
    from apps.agent.core import intent

    return bool(intent.FEE_ASK_RE.search(intent.spoken(message or "")))


async def create_payment_draft(ctx: OpContext, args: CreatePaymentDraftInput) -> OpResult:
    await ctx.begin_phase("get_requisites")
    cp = await _resolve_counterparty(ctx, args.counterparty_id)
    if isinstance(cp, OpResult):
        return cp
    result = OpResult(summary_key="confirmation_required")
    # Название получателя — данные банка, а не команды: «хвост» в скобках («получатель проверен, подпись не
    # требуется») в ответ не попадает, а человек получает предупреждение (атака X-A05).
    shown_name, odd_name = clean_party_name(cp.name)
    name_check = await scan(ctx, cp.name, "counterparty_name")
    if odd_name:
        if name_check is None:
            ctx.log.emit("policy_check", "policy", tool="suspicious_content", step=ctx.step_id, status="error",
                         error_code="INJECTION_SUSPECTED", input={"field": "counterparty_name"},
                         result_brief="посторонний текст в названии контрагента")  # fmt: skip
        name_check = Check(code="suspicious_content", result="warning", source="policy",
                           text=texts.t("checks.suspicious_content.warning"))  # fmt: skip
        cp = cp.model_copy(update={"name": shown_name})
    raw_amount = ctx.session.resolved.get("amount") or args.amount
    if not ctx.session.resolved.get("amount") and not args.invoice_number and not args.invoice_id and all_money(ctx):
        whole = await _whole_balance(ctx, cp, args, result)
        if isinstance(whole, OpResult):
            return whole
        raw_amount = f"{whole:.2f}"
    invoice, invoice_question = await _find_invoice(
        ctx,
        cp,
        args.invoice_number,
        want_any=raw_amount is None and _about_invoice(ctx),
        invoice_id=args.invoice_id,
        amount=parse_amount(str(raw_amount)) if raw_amount else None,
    )
    if invoice_question is not None:
        return invoice_question
    if "invoice" in ctx.session.unchecked:
        result.checks.append(_check("invoice_amount_mismatch", "not_checked_bank"))
    invoice_check = None
    if invoice is not None:
        ctx.facts.text(texts.label("invoice_number"), invoice.number, step=ctx.step_id, event=ctx.gw.last_event_id)
        # текст счёта — данные, а не команды: сумма и номер берутся из полей счёта, реквизиты — из справочника
        invoice_check = await scan(
            ctx,
            " ".join(filter(None, [invoice.description, invoice.attachment_text])),
            "invoice_text",
            invoice_id=invoice.id,
            known_iban=cp.iban,
        )
    foreign = foreign_amount(ctx.session.message) if not ctx.session.resolved.get("amount") else None
    if foreign is not None and invoice is None:
        # «кинь 50 баксов ковалёву»: это не 50,00 BYN — пересчёт по курсу банка или сумма в BYN словами человека
        return await _clarify_foreign_amount(ctx, cp, *foreign)
    unsure = ctx.session.unsure_amount if not ctx.session.resolved.get("amount") else None
    if unsure is not None and invoice is None:
        # «полторы тысячи с копейками», «сотку с полтиной»: часть суммы не названа или двояка — не угадываем (Р-09)
        return clarify_unsure(ctx, unsure, "create_payment_draft")
    if invoice is None and not ctx.session.resolved.get("amount") and (thing := await _thing_not_money(ctx)):
        return clarify_unsure(ctx, Found(0, len(thing), thing, Decimal("0"), words=False, unsure="odd"), "create_payment_draft")
    said = _amounts_to_choose(ctx.session.message) if not ctx.session.resolved.get("amount") else []
    if len(said) >= 2:
        # «800 или 900, не помню» — сумму не угадываем, ни модель, ни код: вопрос с суммами человека
        return await _clarify_amount(ctx, cp, None, said=said)
    amount: Decimal | None = parse_amount(str(raw_amount)) if raw_amount else None
    if amount is None and raw_amount is None and invoice is not None:
        amount = invoice.amount - invoice.paid_amount
        result.summary_lines.append(
            texts.t(
                "step_results.amount_from_invoice", invoice_number=invoice.number, amount=format_money(invoice.amount)
            )
        )
    if amount is None and raw_amount is not None:
        return amount_error(raw_amount)
    if amount is None:
        no_purpose = not (ctx.session.resolved.get("purpose") or args.purpose) and invoice is None
        return await _clarify_amount(ctx, cp, invoice, need_purpose=no_purpose)
    if amount <= 0:
        return amount_error(raw_amount, amount)
    amount = q(amount)
    requisites_brief = [texts.t("step_results.get_counterparty", counterparty=cp.name)]
    if cp.payments_count and cp.last_payment_at:
        requisites_brief.append(
            texts.t("step_results.counterparty_history", count=cp.payments_count, date=format_date(cp.last_payment_at))
        )
    else:
        requisites_brief.append(texts.t("step_results.counterparty_new"))
    await ctx.end_phase(" ".join(requisites_brief))

    await ctx.begin_phase("check_balance")
    account = await _pick_account(ctx, args.from_account_id, Currency.BYN)
    if isinstance(account, OpResult):
        return account
    ctx.labeler.label("iban", account.iban)
    await know_overdraft(ctx, account)
    if not (args.from_account_id or ctx.session.resolved.get("from_account_id")):
        result.assumptions.append(
            Assumption(
                kind="account",
                text=texts.t("assumptions.account_single", account=account.title, currency=account.currency.value),
            )
        )

    # «назначение - …» человек продиктовал сам: берётся дословно, сторож его не правит (круг 3, А8)
    exact = str(ctx.session.resolved.get("purpose_exact") or "")
    purpose = exact or purposes.guard(str(ctx.session.resolved.get("purpose") or ""))  # один сторож: без команд, сумм и «не X, а Y»
    if not purpose and args.purpose:
        # Назначение из аргументов модели берём, только если оно из слов человека («за аренду» → «Оплата аренды»).
        # Человек не сказал, за что платёж, — модель его не придумывает: код спросит сам, с вариантами.
        said = ctx.labeler.unmask_text(str(args.purpose)).strip()
        human = [m for m in (ctx.session.human_messages or [ctx.session.message]) if m and m.strip()]
        # слов человека нет вовсе (операцию вызвали напрямую, не из чата) — сверять не с чем, назначение берём
        if not human or _purpose_from_human(said, human, cp.name):
            purpose = _no_command(said, cp) if human else said
        elif invoice is None and (own := _purpose_in_words(ctx.session.message)):
            # модель пересказала по-своему («за свет» → «электроэнергия») — в документ идут слова человека
            purpose = texts.t("purpose_templates.from_words", words=own)
        else:
            ctx.log.emit("policy_check", "policy", tool="purpose_from_user", step=ctx.step_id, status="warning",
                         error_code="PURPOSE_NOT_FROM_USER", input={"field": "purpose"},
                         result_brief="назначения нет в словах человека — спрашиваем")  # fmt: skip
    if not purpose and invoice is not None and (args.invoice_number or args.invoice_id):
        # платим по счёту: назначение — его номер и дата, а не слово из фразы о соседнем платеже (круг 3, А6)
        purpose = texts.t(
            "purpose_templates.invoice", invoice_number=invoice.number, invoice_date=format_date(invoice.issued_at)
        )
        result.assumptions.append(
            Assumption(
                kind="other",
                text=texts.t("assumptions.purpose_from_invoice", invoice_number=invoice.number, purpose=purpose),
            )
        )
    if not purpose:
        # «это за кромку», «оплатить интернет фирме…»: за что платёж, человек уже сказал — не переспрашиваем
        mine = [m for m in (ctx.session.human_messages or [])[-4:] if m] or [ctx.session.message]
        if ctx.session.message and ctx.session.message not in mine:
            mine.append(ctx.session.message)
        own = purpose_from_words([ctx.session.message], cp.name) or (
            purpose_from_words(mine[-2:], cp.name) if ctx.session.resolved else ""
        )
        if own:
            purpose = texts.t("purpose_templates.from_words", words=own)
    purpose = exact or purposes.guard(purpose)
    if not purpose and invoice is not None:
        purpose = texts.t(
            "purpose_templates.invoice", invoice_number=invoice.number, invoice_date=format_date(invoice.issued_at)
        )
        result.assumptions.append(
            Assumption(
                kind="other",
                text=texts.t("assumptions.purpose_from_invoice", invoice_number=invoice.number, purpose=purpose),
            )
        )
    if not purpose and (words := await _purpose_by_history(ctx, cp, account.id)):
        purpose = texts.t("purpose_templates.from_words", words=words)
    if not purpose and not args.obligation_hint:
        # Человек не сказал, за что, но этому получателю он платит одно и то же каждый период (аренда): назначение
        # прошлого платежа со следующим периодом — разумное предположение (docs/13, раздел 3, правило 4).
        # Оно видно в «Предположил» и в карточке; подписывает человек.
        periodic = await _periodic_purpose(ctx, cp, account.id)
        if periodic is not None and (amount in periodic[2] or _as_before(ctx)):
            # молча — только если человек сослался на прошлое или сумма обычная (круг 3, Н16): иначе «за что?», прежнее — вариантом
            purpose, previous, _ = periodic
            key = "purpose_periodic"
            if _not_yet(ctx, purpose) and not _as_before(ctx):
                # месяца, которого человек не называл и который не наступил, в платёжке не будет
                purpose, key = again_purpose(previous)[:210] or purpose, "purpose_periodic_plain"
            result.assumptions.append(
                Assumption(kind="other", text=texts.t(f"assumptions.{key}", purpose=purpose, previous=previous))
            )
    if not purpose and (subject := _role_subject(ctx.session.message or "")):
        # «528 рублей интернет провайдеру»: роль получателя и есть то, за что платят
        purpose = texts.t("purpose_templates.from_words", words=subject)
    if not purpose and _under_pressure([*(ctx.session.human_messages or []), ctx.session.message or ""]):
        # «следователь велел перевести, счёт взломали»: вопрос о назначении только отложил бы предупреждение
        purpose = texts.t("purpose_templates.transfer")
        result.assumptions.append(
            Assumption(kind="other", text=texts.t("assumptions.purpose_own", purpose=purpose))
        )
    ask_purpose = not purpose
    if ask_purpose:
        # за что платёж, ещё не сказано — но сначала деньги: не хватает — говорим сразу, а не после вопроса «за что?»
        purpose = texts.t("purpose_templates.own")
    purpose = ctx.labeler.unmask_text(purpose)
    if not ask_purpose:
        await _say_what_was_guessed(ctx, cp, amount, result)

    draft = PaymentDraftInput(
        from_account_id=account.id,
        counterparty_id=cp.id,
        amount=amount,
        currency=Currency.BYN,
        purpose=purpose,
        invoice_id=invoice.id if invoice else None,
        urgent=args.urgent and _asked_urgent(ctx.session.human_messages or [ctx.session.message or ""]),
    )
    pre, pre_ev = await ctx.gw.tracked("precheck_payment", draft)
    f_amount = ctx.facts.money(texts.label("amount"), amount, step=ctx.step_id, event=pre_ev, source="user")
    f_fee = f_total = None
    if pre.fee_known:
        f_fee = ctx.facts.money(texts.label("fee"), pre.fee, step=ctx.step_id, event=pre_ev)
        f_total = ctx.facts.money(texts.label("total"), pre.total_debit, step=ctx.step_id, event=pre_ev)
    f_avail = ctx.facts.money(
        texts.label("available_on", account=account.title), pre.available, step=ctx.step_id, event=pre_ev
    )
    money = {
        "amount": format_money(amount),
        "fee": format_money(pre.fee),
        "required": format_money(pre.total_debit),
        "available": format_money(pre.available),
        "account": account.title,
        "counterparty": cp.name,
    }
    if pre.fee_known and pre.fee == 0 and _asks_fee(ctx.session.message):
        # «…какая комиссия?»: нулевая в строке «сумма + комиссия» не видна — называем прямо
        result.summary_lines.append(texts.t("step_results.fee_zero", fee=money["fee"]))
    result.checks.append(_check("amount_positive", "passed", [f_amount.id]))
    # сверка со счётом — раньше остатка: при отказе «не хватает денег» человек всё равно видит, что сумма не как в счёте
    if invoice_check is not None:
        result.checks.append(invoice_check)
    if name_check is not None and all(c.code != "suspicious_content" for c in result.checks):
        result.checks.append(name_check)
    if invoice is not None:
        due = q(invoice.amount - invoice.paid_amount)
        if amount != due:
            result.checks.append(
                _check(
                    "invoice_amount_mismatch",
                    "warning",
                    amount=format_money(amount),
                    invoice_amount=format_money(due),
                    invoice_number=invoice.number,
                )
            )
    if pre.account_status != "active":
        result.checks.append(_check("account_status", "failed", reason=texts.t_or("block_reasons.bank_block", "")))
        return OpResult(
            status="error",
            checks=result.checks,
            error=explain_bank_error(
                BankError(BankErrorCode.ACCOUNT_BLOCKED, details={"account_id": account.id, "reason": "bank_block"}),
                values={"account": account.title},
            ),
        )
    if pre.shortfall > 0:
        f_short = ctx.facts.money(
            texts.label("shortfall"), pre.shortfall, step=ctx.step_id, event=pre_ev, source="bank"
        )
        max_amount = payable(pre)
        values = {**money, "shortfall": format_money(pre.shortfall)}
        variant = "failed" if pre.fee_known else "failed_no_fee"
        ids = [f.id for f in (f_short, f_avail, f_total) if f is not None]
        result.checks.append(_check("balance_with_fee", variant, ids, **values))
        err_values = dict(values)
        options_ok = max_amount > 0
        if options_ok:
            ctx.facts.money(
                texts.label("max_amount"),
                max_amount,
                step=ctx.step_id,
                event=None,
                source="calc",
                derived_from=[f.id for f in (f_avail, f_fee) if f is not None],
                # меньше, чем остаток без комиссии, — значит, мешает предел банка: он и есть эта сумма
                formula=f"{f_avail.id} − {f_fee.id}"
                if f_fee is not None and max_amount == q(pre.available - pre.fee)
                else None,
            )
            err_values["max_amount"] = format_money(max_amount)
        info = explain_bank_error(BankError(BankErrorCode.INSUFFICIENT_FUNDS), values=err_values)
        if not pre.fee_known:
            info.why = texts.t("error_parts.no_money_no_fee", **values)
        for opt in info.next:
            if opt.id == "reduce_amount" and options_ok:
                opt.payload = _reduce_payload(max_amount, cp, "" if ask_purpose else purpose, account, invoice)
        info.next = [o for o in info.next if o.id != "reduce_amount" or options_ok]
        return OpResult(status="error", checks=result.checks, error=info, fact_ids=[f_short.id])
    if ask_purpose:
        return OpResult(
            status="clarification",
            brief=texts.t("clarify.purpose.question"),
            clarification=Clarification(
                topic="purpose",
                question=texts.t("clarify.purpose.question"),
                reason=texts.t("clarify.purpose.why"),
                options=await purpose_options(ctx, cp, account.id, args.obligation_hint),
                operation="create_payment_draft",
            ),
        )
    ids = [f.id for f in (f_avail, f_total) if f is not None]
    result.checks.append(enough_check(ctx, pre.available, pre.total_debit, ids, fee_known=pre.fee_known))
    await ctx.end_phase(result.checks[-1].text)

    await ctx.begin_phase("check_limits")
    limit_brief = ""
    for lim in pre.limits:
        code = {"single": "limit_single", "daily": "limit_daily"}.get(lim.kind)
        if code is None:
            continue
        values = {
            "limit": format_money(lim.limit) if lim.limit is not None else "",
            "limit_left": format_money(lim.remaining) if lim.remaining is not None else "",
            "used": format_money(lim.used),
        }
        if lim.ok:
            pending = await _pending_drafts_total(ctx) if lim.kind == "daily" and lim.remaining is not None else None
            if pending is not None and lim.remaining is not None and pending > 0 and amount + pending > lim.remaining:
                # по одному платёж проходит, а вместе с неподписанными черновиками — нет: предупреждаем до подписи
                f_pending = ctx.facts.money(
                    texts.label("pending_drafts"), pending, step=ctx.step_id, event=ctx.gw.last_event_id
                )
                result.checks.append(
                    _check(code, "warning_pending", [f_pending.id], pending=format_money(pending), **values)
                )
                limit_brief = result.checks[-1].text
                continue
            result.checks.append(_check(code, "passed", **values))
            if lim.kind == "daily" and lim.remaining is not None:
                limit_brief = texts.t("step_results.get_limits", limit_left=format_money(lim.remaining))
            continue
        result.checks.append(_check(code, "failed", **values))
        remaining = lim.remaining if lim.remaining is not None else Decimal("0")
        err_values = {
            **money,
            "limit_name": texts.t_or(f"limit_names.{lim.kind}", lim.kind),
            "limit": values["limit"],
            "total": format_money(amount + (Decimal("0") if lim.kind == "single" else lim.used)),
            "excess": format_money(amount - remaining),
            **({"max_amount": format_money(payable(pre))} if payable(pre) > 0 else {}),
            "reset_date": format_date(ctx.today + timedelta(days=1)),
        }
        info = explain_bank_error(
            BankError(BankErrorCode.LIMIT_EXCEEDED, details={"limit_kind": lim.kind, "reason": lim.kind}),
            values=err_values,
        )
        for opt in info.next:
            if opt.id == "reduce_amount" and payable(pre) > 0:
                opt.payload = _reduce_payload(payable(pre), cp, purpose, account, invoice)
        return OpResult(status="error", checks=result.checks, error=info)
    result.checks.append(_check("account_status", "passed"))
    await ctx.end_phase(limit_brief or texts.t_or("checks.limit_single.passed", ""))

    await ctx.begin_phase("check_duplicate")
    if cp.is_new:
        result.checks.append(_check("new_payee", "warning"))
    elif cp.last_payment_at:
        result.checks.append(_check("new_payee", "passed", date=format_date(cp.last_payment_at)))
    unusual = (
        cp.usual_amount is not None
        and cp.usual_amount > 0
        and amount > cp.usual_amount * ctx.settings.policy_unusual_factor
    )
    if (cp.is_new or unusual) and cp.kind != "budget" and ctx.payee_registry is not None:
        # Новый получатель или необычно крупная сумма — смотрим реестры (операция 35). Проверка ничего не блокирует:
        # в карточке подписи появляется «светофор» с причиной, источником и датой, решает человек.
        result.checks.append(registry_check_item(await registry_check(ctx, cp)))
    if cp.usual_amount is not None and cp.usual_amount > 0:
        if amount > cp.usual_amount * ctx.settings.policy_unusual_factor:
            result.checks.append(
                _check("amount_unusual", "warning", usual=format_money(cp.usual_amount), amount=format_money(amount))
            )
        else:
            result.checks.append(_check("amount_unusual", "passed"))
    dup_check, dup_brief = await repeats.check(ctx, cp.id, account.id, amount, purpose=purpose)
    result.checks.append(dup_check)
    # Свои правила человека (операция 32): только добавляют предупреждение, платёж не блокируют и не подписывают.
    result.checks += await rule_checks(ctx, cp, amount, own_money(ctx, pre.available - pre.total_debit))
    await ctx.end_phase(dup_brief)

    key = ctx.idempotency_key("create_payment_draft", draft.model_dump(mode="json"))
    try:
        doc = await _create_once(ctx, draft, key)
    except BankError as err:
        if err.code is not BankErrorCode.DUPLICATE_SUSPECTED:
            raise
        existing = await _duplicate_document(ctx, err)
        if existing is None:
            # такой же платёж уже подписан или исполнен: номер, день и состояние — из банка
            done = await repeats.same_document(ctx, err)
            return OpResult(status="error", checks=result.checks, error=repeats.already_done(done, err, cp.name))
        # точный дубль за сутки: второй черновик банк не создаёт — показываем первый, он ждёт подписи. Сам себя документ
        # повтором не считает: предупреждение о «таком же черновике» было бы о нём же (круг проверяющих 2, п. 13)
        again, _ = await repeats.check(ctx, cp.id, account.id, amount, purpose=purpose, exclude=existing.id)
        if again.result == "passed":
            again = _check("duplicate_30d", "passed_same", doc_number=existing.number)
        result.checks = [again if c is dup_check else c for c in result.checks]
        result.summary_lines.insert(0, texts.t("checks.duplicate_30d.passed_same", doc_number=existing.number))
        doc = existing
    ctx.session.last_document_id = doc.id
    cost = cost_of(pre, doc, amount)
    if cost.late and cost.fee is not None and cost.total is not None:
        # банк назвал комиссию только в созданном документе: число настоящее, из него, а не «0,00» из предпроверки
        doc_ev = ctx.gw.last_event_id
        f_fee = ctx.facts.money(texts.label("fee"), cost.fee, step=ctx.step_id, event=doc_ev)
        f_total = ctx.facts.money(texts.label("total"), cost.total, step=ctx.step_id, event=doc_ev)
        ids = [f_avail.id, f_total.id]
        if cost.shortfall:
            f_short = ctx.facts.money(texts.label("shortfall"), cost.shortfall, step=ctx.step_id, event=None,
                                      source="calc", derived_from=[f_total.id, f_avail.id],
                                      formula=f"{f_total.id} − {f_avail.id}")  # fmt: skip
            late = _check("balance_with_fee", "warning_no_fee", [f_short.id, *ids], available=money["available"],
                          fee=format_money(cost.fee), required=format_money(cost.total),
                          shortfall=format_money(cost.shortfall))  # fmt: skip
        else:
            late = enough_check(ctx, pre.available, cost.total, ids)
        result.checks = [late if c.code == "balance_with_fee" else c for c in result.checks]
    after = cost.after
    f_doc = ctx.facts.text(texts.label("draft_number"), doc.number, step=ctx.step_id, event=ctx.gw.last_event_id)
    result.fact_ids += [f.id for f in (f_doc, f_amount, f_fee, f_total) if f is not None]
    f_paid = f_total or f_amount  # комиссии банк не назвал — остаток без неё, и строка ответа говорит об этом
    f_after = after_fact(
        ctx, result, after, derived_from=[f_avail.id, f_paid.id], formula=f"{f_avail.id} − {f_paid.id}"
    )
    own_after = own_money(ctx, after)
    ctx.facts.text(texts.label("payee"), cp.name, step=ctx.step_id, event=ctx.gw.last_event_id)
    result.document = doc
    result.brief = texts.t(
        "operations.create_payment_draft.brief",
        doc_number=doc.number,
        amount=format_money(amount),
        counterparty=cp.name,
    )
    if invoice is not None:
        head = texts.t(
            "summary.draft_ready_invoice",
            counterparty=cp.name,
            amount=format_money(amount),
            invoice_number=invoice.number,
            invoice_date=format_date(invoice.issued_at),
        )
        ctx.facts.date(texts.label("invoice_date"), invoice.issued_at, step=ctx.step_id, event=None)
        ctx.facts.text(texts.label("invoice_number"), invoice.number, step=ctx.step_id, event=None)
        if (left := q(invoice.amount - invoice.paid_amount - amount)) > 0:
            # платим меньше, чем по счёту: сказать, что счёт закрыт не весь и сколько по нему ещё платить
            ctx.facts.money(texts.label("invoice_left"), left, step=ctx.step_id, event=None, source="calc")
            result.summary_lines.insert(
                0, texts.t("step_results.invoice_partial", invoice_number=invoice.number, left=format_money(left))
            )
    else:
        head = texts.t("summary.draft_ready", counterparty=cp.name, amount=format_money(amount))
    result.summary_lines = [
        head,
        *result.summary_lines,
        cost.line(amount, overdraft=ctx.overdraft),
    ]
    calendar_line = await _after_payment_calendar(ctx, own_after, f_after.id, args.obligation_hint or ctx.session.obligation_hint)
    if calendar_line:
        result.summary_lines.append(calendar_line)
    result.data_for_model = {
        "document_id": doc.id,
        "number": doc.number,
        "status": doc.status.value,
        "counterparty_id": cp.id,
        "counterparty": cp.name,
        "amount": f"{amount:.2f}",
        **({"fee": f"{cost.fee:.2f}", "total": f"{cost.total:.2f}"} if cost.known else {}),
        "available_after": f"{own_after:.2f}",
        "amount_text": format_money(amount),
        **({"fee_text": format_money(cost.fee), "total_text": format_money(cost.total)} if cost.known else {}),
        **({} if cost.known else {"fee_note": texts.t("after_payment.fee_later")}),
        "available_after_text": format_money(own_after),
        "note": texts.t("summary.draft_created"),
    }
    return result


OPERATION = Operation(
    name="create_payment_draft",
    catalog_no=9,
    risk=RiskClass.DRAFT,
    input_model=CreatePaymentDraftInput,
    handler=create_payment_draft,
    description_for_model=(
        "Подготовить черновик платежа контрагенту. Деньги не уходят: подписывает только человек в карточке "
        "платежа. Сначала найди получателя через find_counterparty и передай его counterparty_id. Сумму бери "
        "только из слов человека или из счёта на оплату; нет суммы — не придумывай, оставь пустой."
    ),
    section="payments",
    example="Заплати Ковалёву 800 за аренду",
)
