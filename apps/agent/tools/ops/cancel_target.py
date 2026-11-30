"""Какой документ отменить — по словам человека, а не по догадке модели или кода (круг проверяющих 2, п. 18).

«Отмени вторую, технонструмент» отменяло последний подготовленный документ — чужой. Правило одно для всех путей (код, правила,
модель, чужая программа не в счёт — она называет документ сама):

- назван номер, получатель (в любом падеже, с опечаткой), сумма, вид или порядковое — ищем среди неподписанных ровно его;
- названное противоречит само себе («вторую», а имя — другого) — вопрос с вариантами;
- подписанный или исполненный документ целью не становится, пока есть неподписанные: вопрос, какой из них. Номер назван
  прямо — честный ответ про этот номер;
- ничего не названо и неподписанных несколько — вопрос. «Его» и отмена сразу после карточки — документ, о котором речь.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from apps.agent import texts
from apps.agent.core import intent, payees, references
from apps.agent.tools.context import Clarification, OpContext, OpResult
from apps.agent.tools.doc_number import by_number
from apps.agent.tools.payee_match import role_alias
from apps.common.agent_response import Option
from apps.common.bank import EDITABLE_STATUSES, BankError, Document
from apps.common.money import format_date, format_money
from apps.common.naming import clean_party_name

ROWS = 8
# просьба об отмене словами: без неё операцию зовёт поправка документа, и какой отменять, она знает сама
ASKS_RE = re.compile(
    r"(?<![а-я])(?:отмен\w*|атмен\w*|атмян\w*|адмян\w*|адмен\w*|аннулир\w*|удал(?:и|ите|ить|яй|яйте)|убер(?:и|ите)|убрать|сотр(?:и|ите)|стереть|выкин\w*|скасу\w*|скасав\w*|"
    r"снес(?:и|ите)|сними(?:те)?|не\s+нуж(?:ен|на|но|ны)|не\s+надо|не\s+трэба|не\s+патрэб\w*|не\s+провод\w*|чтобы\s+(?:его|ее)\s+не\s+было)"
)
THIS_RE = re.compile(r"(?<![а-я])(?:его|ее|этот|эту|это|этого|этой|тот|ту|того|той|яго|гэты|гэту|гэта)(?![а-я])")
NUMBERED_RE = re.compile(r"(?:№|номер\w*|(?<![a-z])no|(?<![а-я])нумар\w*)\s*(\d{1,10})(?!\d)")
BARE_RE = re.compile(r"(?<![\d.,])(\d{1,10})(?![\d.,]?\d)(?!\s*(?:руб|р\.|byn|коп|%))")
# вид документа словами → типы банка
KINDS: tuple[tuple[re.Pattern[str], frozenset[str]], ...] = (
    (re.compile(r"напоминани|напамин"), frozenset({"assistant_reminder"})),
    (re.compile(r"(?<![а-я])правил(?:о|а|у)"), frozenset({"assistant_rule"})),
    (re.compile(r"автоплат|регулярн|постоянн\w+\s+инструкц"), frozenset({"payment_schedule"})),
    (re.compile(r"шаблон|образец"), frozenset({"payment_template"})),
    (re.compile(r"(?:выставленн\w+|сч[её]т\w*\s+(?:покупател|клиент|на\s+оплату))|(?<![а-я])сч[её]т\s+для"), frozenset({"invoice_issue"})),
    (re.compile(r"депозит|дэпазит|(?<![а-я])вклад"), frozenset({"deposit_order"})),
    (re.compile(r"валют|доллар|долар|бакс|евро|обмен|конвертац"), frozenset({"fx_order"})),
    (re.compile(r"зарплат|ведомост|заробн|реестр"), frozenset({"salary"})),
    (re.compile(r"погашени|пагашенн|досрочн"), frozenset({"loan_repayment"})),
    (re.compile(r"налог|падатк|фсзн|имнс|взнос|подоходн"), frozenset({"budget_payment"})),
    (re.compile(r"(?:перевод|платеж|перавод)\w*\s+(?:себе|сабе)|(?:себе|сабе)\s+на\s+карт|личн\w+\s+(?:карт|доход)|между\s+(?:своими\s+)?счет"), frozenset({"own_transfer"})),
    (re.compile(r"блокировк|разблокировк|лимит\w*\s+(?:по\s+)?карт|перевыпуск"), frozenset({"card_action"})),
    (re.compile(r"заявк|справк|даведк|обращени|пакет\w*\s+услуг|(?<![а-я])карт[ауые](?![а-я])|овердрафт"), frozenset({"request"})),
    (re.compile(r"контрагент|карточк\w+\s+получател|получател\w+\s+нов"), frozenset({"counterparty_card"})),
    (re.compile(r"пакет\w*\s+платеж|сводн\w+"), frozenset({"payment_batch"})),
)
PAYMENTS = frozenset({"payment_order", "budget_payment", "own_transfer", "salary", "payment_batch", "loan_repayment"})
PAYMENT_WORD_RE = re.compile(r"платеж|платежк|плацеж|плацяж|перевод|пераказ|поручени|оплат")


async def resolve(ctx: OpContext, args: Any) -> tuple[Document, str | None] | OpResult | None:
    """Документ, который человек назвал; вопрос, если назвал неоднозначно; None — решают прежние правила операции."""
    view = ctx.session
    low = references.spoken(view.message)
    if view.direct or view.resolved.get("document_id") or (args.document_id and view.replacing == args.document_id):
        return None  # чужая программа назвала документ сама; вариант выбран человеком; поправка знает, что меняет
    if not ASKS_RE.search(low):
        return None
    docs, ev = await ctx.gw.tracked("list_documents", limit=100)
    docs = sorted(docs, key=lambda d: (d.created_at, int(d.number) if d.number.isdigit() else 0), reverse=True)
    unsigned = [d for d in docs if d.status in EDITABLE_STATUSES]
    said = _Said(view.message, low, docs, unsigned)
    named = await _by_payee(ctx, said, unsigned, args)
    if said.number:
        hit = by_number(docs, said.number)
        if hit is None:
            return None  # такого номера нет — обычное «не нашёл»
        if named.wrong(hit) and hit.status in EDITABLE_STATUSES:
            return _ask(ctx, [hit, *(d for d in unsigned if d in named.docs)], "contradiction")
        return hit, ev  # номер назван прямо: исполненный — честный ответ про этот номер
    sets = [rows for rows in (named.docs if named.said else None, said.by_amount, said.by_order, said.by_kind) if rows is not None]
    if not sets:
        return _unnamed(ctx, low, docs, unsigned, ev)
    both = [d for d in unsigned if all(d in rows for rows in sets)]
    if len(both) == 1:
        return both[0], ev
    if both:
        fresh = [d for d in both if d.id == view.just_prepared]
        return (fresh[0], ev) if fresh else _ask(ctx, both, "several")
    if named.said and not named.docs:
        # назван получатель, у которого неподписанного нет: чужой документ не трогаем
        theirs = next((d for d in docs if d.payee is not None and d.payee.id in named.ids), None)
        if not unsigned:
            return (theirs, ev) if theirs is not None else None
        return _ask(ctx, unsigned, "other_payee", payee=named.title)
    if said.by_amount is not None and not said.by_amount and not named.said:
        return None  # на эту сумму неподписанного нет — об этом скажет операция
    some = [d for d in unsigned if any(d in rows for rows in sets)]
    return _ask(ctx, some or unsigned, "contradiction") if unsigned else None


class _Said:
    """Что в просьбе названо, кроме получателя: номер, сумма, порядковое, вид документа."""

    def __init__(self, message: str, low: str, docs: list[Document], unsigned: list[Document]) -> None:
        self.number = self._number(low, docs, unsigned)
        rest = re.sub(rf"(?<!\d){self.number}(?!\d)", " ", message, count=1) if self.number else message
        amounts = [a for a in intent.user_amounts(rest) if a > 0] if not self.number else []
        self.by_amount = [d for d in unsigned if d.amount in amounts] if amounts else None
        self.by_order = self._order(low, unsigned)
        kind = next((types for rx, types in KINDS if rx.search(low)), None)
        found = [d for d in unsigned if d.type in kind] if kind is not None else []
        if not found and PAYMENT_WORD_RE.search(low):
            payments = [d for d in unsigned if d.type in PAYMENTS]
            found = payments if payments and len(payments) < len(unsigned) else []
        self.by_kind = found or None

    @staticmethod
    def _number(low: str, docs: list[Document], unsigned: list[Document]) -> str:
        m = NUMBERED_RE.search(low)
        if m is not None:
            return m.group(1)
        known = {d.number for d in docs}
        amounts = {f"{d.amount:.0f}" for d in unsigned if d.amount is not None}
        bare = [x for x in BARE_RE.findall(low) if x in known]
        # «отмени 164» — номер; «отмени на 150» и число, равное сумме неподписанного, — сумма
        return next((x for x in bare if x not in amounts and not re.search(rf"(?<![а-я])на\s+{x}(?!\d)", low)), "")

    @staticmethod
    def _order(low: str, unsigned: list[Document]) -> list[Document] | None:
        got = references.ordinal(low)
        if got is None or len(unsigned) < 2 or re.search(r"(?:перв|втор|трет)\w*\s+раз", low):
            return None
        n = got[0]
        if n == -1:
            return [unsigned[0]]  # «последний» — тот, что подготовили последним
        if n == -2:
            return [unsigned[1]]
        return [unsigned[n]] if n < len(unsigned) else []


class _Named:
    """Получатель, названный в просьбе: его неподписанные документы."""

    def __init__(self, said: bool, ids: set[str], docs: list[Document], title: str = "") -> None:
        self.said, self.ids, self.docs, self.title = said, ids, docs, title

    def wrong(self, doc: Document) -> bool:
        return self.said and (doc.payee is None or doc.payee.id not in self.ids)


async def _by_payee(ctx: OpContext, said: _Said, unsigned: list[Document], args: Any) -> _Named:
    """Кто назван: точно или с опечаткой — по справочнику; с двумя опечатками — только среди получателей неподписанных;
    «арендодателю» — по метке. Слова модели принимаются, только если они есть в просьбе."""
    message = ctx.session.message
    try:
        book = await ctx.gw.directory()
    except BankError:
        book = []
    waiting = {d.payee.id: d for d in unsigned if d.payee is not None}
    found = [m for m in payees.mentions(message, book) if not _is_kind_word(message[m.start : m.end])]
    ids = {cp.id for m in found for cp in m.cps}
    titles = [m.cps[0].name for m in found if m.cps]
    if not ids:
        for doc in waiting.values():
            if _looks_like(message, doc.payee.name):  # type: ignore[union-attr]
                ids.add(doc.payee.id)  # type: ignore[union-attr, arg-type]
                titles.append(doc.payee.name)  # type: ignore[union-attr]
    if not ids and (alias := role_alias(message)) is not None and not any(rx.search(references.spoken(message)) for rx, _ in KINDS):
        try:
            rows = [m.counterparty for m in await ctx.gw.search_counterparties(alias)]
        except BankError:
            rows = []
        ids = {cp.id for cp in rows}
        titles = [cp.name for cp in rows]
    if not ids and args.counterparty_query:
        query = ctx.labeler.unmask_text(args.counterparty_query)
        words = [w for w in re.findall(r"[а-яё]{4,}", query.lower()) if not _is_kind_word(w)]
        if any(_looks_like(message, w) for w in words):
            try:
                rows = [m.counterparty for m in await ctx.gw.search_counterparties(query) if m.score >= 0.85]
            except BankError:
                rows = []
            ids = {cp.id for cp in rows}
            titles = [cp.name for cp in rows]
    for doc in waiting.values():
        ctx.labeler.register_counterparty(doc.payee.name, doc.payee.unp, doc.payee.iban)  # type: ignore[union-attr]
    docs = [d for d in unsigned if d.payee is not None and d.payee.id in ids]
    return _Named(bool(ids), ids, docs, clean_party_name(titles[0])[0] if titles else "")


def _is_kind_word(words: str) -> bool:
    low = references.spoken(words)
    return any(rx.search(low) for rx, _ in KINDS) or bool(PAYMENT_WORD_RE.search(low))


def _looks_like(message: str, name: str) -> bool:
    """Слово просьбы похоже на слово названия: «технонструмнт» — «ТехноИнструмент». Короткие слова не сравниваются."""
    words = re.findall(r"[а-я]{6,}", references.spoken(message))
    quoted = re.findall(r"[«„\"]([^»“\"]+)[»“\"]", name) or [name]
    parts = [p for q in quoted for p in re.findall(r"[а-я]{6,}", references.spoken(q))]
    return any(w[0] == p[0] and SequenceMatcher(None, w, p).ratio() >= 0.8 for w in words if not _is_kind_word(w) for p in parts)


def _unnamed(ctx: OpContext, low: str, docs: list[Document], unsigned: list[Document], ev: str | None) -> tuple[Document, str | None] | OpResult | None:
    """Ничего не названо: «его» — документ, о котором речь; сразу после карточки — он же; дальше — единственный или вопрос."""
    view = ctx.session
    focus = next((d for d in docs if d.id == view.last_document_id), None)
    if THIS_RE.search(low) and focus is not None:
        if focus.status in EDITABLE_STATUSES or not unsigned:
            return focus, ev
        return _ask(ctx, unsigned, "done", number=focus.number, status=_status(focus))
    fresh = next((d for d in unsigned if d.id == view.just_prepared), None)
    if fresh is not None:
        return fresh, ev
    if not unsigned:
        return None
    if focus is not None and focus.status not in EDITABLE_STATUSES and focus.id in view.drafts:
        return _ask(ctx, unsigned, "done", number=focus.number, status=_status(focus))
    return (unsigned[0], ev) if len(unsigned) == 1 else _ask(ctx, unsigned, "several")


def _status(doc: Document) -> str:
    return texts.t_or(f"doc_status.{doc.status.value}.label", doc.status.value).lower()


def option(doc: Document, n: int) -> Option:
    """«№ 164 — 1 120,00 BYN, ООО „ТехноИнструмент“», подсказкой — вид и дата."""
    payee = clean_party_name(doc.payee.name)[0] if doc.payee is not None else ""
    what = [format_money(doc.amount, doc.currency) if doc.amount is not None else "", payee or (doc.title or "")]
    label = " — ".join(x for x in (f"№ {doc.number}", ", ".join(x for x in what if x)) if x)
    hint = ", ".join(x for x in (doc.title or "", format_date(doc.created_at.date())) if x)
    return Option(id=f"o{n}", label=label, hint=hint, payload={"document_id": doc.id})


def _ask(ctx: OpContext, rows: list[Document], why: str, **values: str) -> OpResult:
    unique = list({d.id: d for d in rows}.values())[:ROWS]
    for d in unique:
        if d.payee is not None:
            ctx.labeler.register_counterparty(d.payee.name, d.payee.unp, d.payee.iban)
    options = [option(d, n) for n, d in enumerate(unique, start=1)]
    options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
    question = texts.t(f"clarify.cancel.{why}", **values)
    return OpResult(
        status="clarification", brief=question,
        clarification=Clarification(topic="reference", question=question, reason=texts.t("clarify.cancel.why"), options=options,
                                    operation="cancel_document"),
    )  # fmt: skip
