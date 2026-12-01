"""Какой документ отменить — по словам человека, а не по догадке модели или кода (круг проверяющих 2, п. 18, 39 и 41).

«Отмени вторую, технонструмент» отменяло последний подготовленный документ — чужой, а «отмени 176 и 177» теряло 176. Правило одно
для всех путей (код, правила, модель; чужая программа не в счёт — она называет документ сама):

- назван номер, получатель (в любом падеже, с опечаткой), сумма, вид или порядковое — ищем среди неподписанных ровно его;
- названо несколько («176 и 177», «оба», «и депозит и кредит», «все, кроме савицкого») — отменяются все названные, о каждом сказано;
- взятое назад не в счёт: «№ 163, ой нет, № 166» — это 166;
- названное противоречит само себе («вторую», а имя — другого) — вопрос с вариантами;
- подписанный или исполненный документ целью не становится, пока есть неподписанные: вопрос, какой из них. Номер назван
  прямо — честный ответ про этот номер;
- ничего не названо и неподписанных несколько — вопрос. «Его» и отказ сразу после карточки — документ, о котором речь.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from apps.agent import doc_words, texts
from apps.agent.core import payees, references, takeback, undo
from apps.agent.tools.context import Clarification, OpContext, OpResult
from apps.agent.tools.payee_match import role_alias
from apps.common.agent_response import Option
from apps.common.bank import EDITABLE_STATUSES, BankError, Document
from apps.common.money import format_date, format_money
from apps.common.naming import clean_party_name

ROWS = 8
THIS_RE = re.compile(r"(?<![а-я])(?:его|ее|этот|эту|это|этого|этой|тот|ту|того|той|яго|яе|гэты|гэту|гэта|гэтага)(?![а-я])")
THEM_RE = re.compile(r"(?<![а-я])(?:их|эти|гэтыя)(?![а-я])")
# вид документа словами → типы банка; у заявок разного рода тип один, их различает вид заявки
_CARD_RE = r"(?<![а-я])карт(?:а|у|е|ы|ой|ам|ами|ах|очк\w*)(?![а-я])"
KINDS: tuple[tuple[re.Pattern[str], frozenset[str], str], ...] = (
    (re.compile(r"напоминани|напамин"), frozenset({"assistant_reminder"}), ""),
    (re.compile(r"(?<![а-я])правил(?:о|а|у)"), frozenset({"assistant_rule"}), ""),
    (re.compile(r"автоплат|регулярн|постоянн\w+\s+инструкц"), frozenset({"payment_schedule"}), ""),
    (re.compile(r"шаблон|образец"), frozenset({"payment_template"}), ""),
    (re.compile(r"(?:выставленн\w+|сч[её]т\w*\s+(?:покупател|клиент|на\s+оплату))|(?<![а-я])сч[её]т\s+для"), frozenset({"invoice_issue"}), ""),
    (re.compile(r"депозит|дэпазит|(?<![а-я])вклад"), frozenset({"deposit_order"}), ""),
    (re.compile(r"валют|доллар|долар|далар|бакс|евро|обмен|конвертац|(?:продаж|покупк)\w*\s+(?:usd|eur)"), frozenset({"fx_order"}), ""),
    (re.compile(r"зарплат|ведомост|заробн|реестр"), frozenset({"salary"}), ""),
    (re.compile(r"погашени|пагашенн|досрочн|кредит|крэдыт"), frozenset({"loan_repayment", "request"}), r"credit|кредит"),
    (re.compile(r"налог|падатк|фсзн|имнс|взнос|подоходн"), frozenset({"budget_payment"}), ""),
    (re.compile(r"(?:перевод|платеж|перавод)\w*\s+(?:себе|сабе)|(?:себе|сабе)\s+на\s+карт|личн\w+\s+(?:карт|доход)|между\s+(?:своими\s+)?счет"), frozenset({"own_transfer"}), ""),
    (re.compile(r"блокировк|разблокировк|лимит\w*\s+(?:по\s+)?карт|перевыпуск"), frozenset({"card_action"}), ""),
    (re.compile(_CARD_RE), frozenset({"card_action", "request"}), r"card|карт"),
    (re.compile(r"справк|даведк"), frozenset({"request"}), r"certificate|справк"),
    (re.compile(r"пакет\w*\s+услуг|тариф"), frozenset({"request"}), r"tariff|пакет"),
    (re.compile(r"овердрафт"), frozenset({"request"}), r"overdraft|овердрафт"),
    (re.compile(r"обращени"), frozenset({"request"}), r"operator|обращени"),
    (re.compile(r"контрагент|карточк\w+\s+получател|получател\w+\s+нов"), frozenset({"counterparty_card"}), ""),
    (re.compile(r"пакет\w*\s+платеж|сводн\w+"), frozenset({"payment_batch"}), ""),
)
# что делают с документом этого вида: «не надо блокировать», «не хочу менять»
DEEDS = {
    "card_action": r"(?:за|раз)?блок\w*", "deposit_order": r"класть|положить|откладывать|вкладывать", "fx_order": r"покупать|продавать|менять|обменивать|купить|продать|обменять",
    "own_transfer": r"переводить|выводить|снимать", "loan_repayment": r"гасить|погашать|вносить", "salary": r"выплачивать|платить", "assistant_reminder": r"напоминать", "request": r"заказывать|оформлять",
}


def fits(doc: Any, types: frozenset[str], detail: str) -> bool:
    if doc.type not in types:
        return False
    if doc.type != "request" or not detail:
        return True
    kind = str((getattr(doc, "details", None) or {}).get("kind") or "")
    return bool(re.search(detail, f"{kind} {(doc.title or '').lower()}"))


PAYMENTS = frozenset({"payment_order", "budget_payment", "own_transfer", "salary", "payment_batch", "loan_repayment"})
PAYMENT_WORD_RE = re.compile(r"платеж|платежк|плацеж|плацяж|перевод|перавод|пераказ|поручени|оплат")
REQUEST_WORD_RE = re.compile(r"(?<![а-я])заявк")
REQUESTS = frozenset({"request", "deposit_order", "fx_order", "card_action", "loan_repayment", "credit_request"})


@dataclass
class Target:
    """Что отменить: названные документы (обычно один), номера, которых в банке нет, и отказ ли это от карточки."""

    docs: list[Document]
    event: str | None = None
    missing: list[str] = field(default_factory=list)
    refused: bool = False
    kept: list[Document] = field(default_factory=list)  # что человек велел оставить: «все, кроме налога»

    @property
    def many(self) -> bool:
        return len(self.docs) + len(self.missing) > 1


async def resolve(ctx: OpContext, args: Any) -> Target | OpResult | None:
    """Документы, которые человек назвал; вопрос, если назвал неоднозначно; None — решают прежние правила операции."""
    view = ctx.session
    if view.direct or view.resolved.get("document_id") or args.document_id in view.replacing:
        return None  # чужая программа назвала документ сама; вариант выбран человеком; поправка знает, что меняет
    if ids := view.resolved.get("document_ids"):  # «Всё, что ждёт подписи» вариантом вопроса
        chosen = [d for d in (await ctx.gw.tracked("list_documents", limit=100))[0] if d.id in ids]
        return Target(chosen, ctx.gw.last_event_id)
    answer = str(view.resolved.get("cancel_words") or "")  # ответ словами на вопрос, какой отменить
    if not (answer or view.refused or undo.ASKS_RE.search(references.spoken(view.message)) or undo.rest(view.message) or undo.edge_verb(view.message)):
        return None  # об отмене в реплике ни слова: документ назвал код этого хода
    docs, ev = await ctx.gw.tracked("list_documents", limit=100)
    docs = sorted(docs, key=lambda d: (d.created_at, int(d.number) if d.number.isdigit() else 0), reverse=True)
    unsigned = [d for d in docs if d.status in EDITABLE_STATUSES]
    offered = [d for d in unsigned if d.id in view.offered] if answer else []
    pick = _Pick(ctx, args, docs, offered or unsigned, ev)
    return await pick.target(undo.without_taken_back(answer) if answer else undo.said(view.message))


@dataclass
class _Named:
    """Что названо в куске просьбы и какие неподписанные под это подходят."""

    pool: list[Document]
    by_amount: list[Document] | None = None
    by_order: list[Document] | None = None
    by_kind: list[Document] | None = None
    by_payee: list[Document] = field(default_factory=list)
    payee_said: bool = False
    ids: set[str] = field(default_factory=set)
    title: str = ""
    kind_missing: bool = False  # назван вид документа, а неподписанного такого вида нет

    @property
    def sets(self) -> list[list[Document]]:
        rows = (self.by_payee if self.payee_said else None, self.by_amount, self.by_order, self.by_kind)
        return [x for x in rows if x is not None]

    def both(self) -> list[Document]:
        return [d for d in self.pool if all(d in rows for rows in self.sets)]


class _Pick:
    """Выбор документов по словам просьбы."""

    def __init__(self, ctx: OpContext, args: Any, docs: list[Document], pool: list[Document], ev: str | None) -> None:
        self.ctx, self.args, self.docs, self.pool, self.ev = ctx, args, docs, pool, ev
        self.kept: list[Document] = []  # что останется: «все, кроме налога»

    async def target(self, low: str) -> Target | OpResult | None:
        view = self.ctx.session
        if undo.excepted(low)[1] and (several := undo.many(undo.excepted(low)[0])):
            return await self._several(low, several)  # «все, кроме 157»: 157 как раз не трогать
        found = undo.numbers(low, [d.number for d in self.docs], [f"{d.amount:.0f}" for d in self.pool if d.amount is not None])
        alone = re.fullmatch(r"[^\d]*(\d{3,10})[^\d]*", low)
        if not found and view.resolved.get("cancel_words") and alone and all(f"{d.amount:.0f}" != alone.group(1) for d in self.pool if d.amount is not None):
            found = [alone.group(1)]  # в ответе одно число, и это не сумма: номер, хотя бы такого и не было
        if len(found) > 1:
            by_number = {d.number: d for d in self.docs}
            return Target([by_number[n] for n in found if n in by_number], self.ev, [n for n in found if n not in by_number])
        if found:
            return await self._one_number(low, found[0])
        if several := undo.many(low):
            return await self._several(low, several)
        pieces = undo.parts(low)
        if len(pieces) > 1 and undo.joined(low):
            rows = [x for x in [await self._named(p) for p in pieces] if x.sets]
            hits = [x.both() for x in rows]
            if len(rows) > 1 and all(len(h) == 1 for h in hits):
                return Target(list({h[0].id: h[0] for h in hits}.values()), self.ev)
            if len(rows) > 1 and any(hits):
                return self._ask([d for h in hits for d in h], "several")
        named = await self._named(low)
        if not named.sets and view.resolved.get("cancel_words"):
            return self._ask(self.pool, "several") if self.pool else None  # ответ ничего не назвал: догадок нет
        if not named.sets:
            if named.kind_missing:
                return self._ask(self.pool, "other_kind") if self.pool else None
            return self._unnamed(low)
        both = named.both()
        if len(both) == 1:
            return Target(both, self.ev, refused=both[0].id == view.refused)
        if both:
            fresh = [d for d in both if d.id in (view.refused, view.just_prepared)]
            return Target(fresh[:1], self.ev, refused=bool(view.refused)) if fresh else self._ask(both, "several")
        if named.payee_said and not named.by_payee:
            # назван получатель, у которого неподписанного нет: чужой документ не трогаем
            theirs = next((d for d in self.docs if d.payee is not None and d.payee.id in named.ids), None)
            if not self.pool:
                return Target([theirs], self.ev) if theirs is not None else None
            return self._ask(self.pool, "other_payee", payee=named.title)
        if named.by_amount is not None and not named.by_amount and not named.payee_said:
            return None  # на эту сумму неподписанного нет — об этом скажет операция
        some = [d for d in self.pool if any(d in rows for rows in named.sets)]
        return self._ask(some or self.pool, "contradiction") if self.pool else None

    async def _one_number(self, low: str, number: str) -> Target | OpResult | None:
        hit = next((d for d in self.docs if d.number == number), None)
        if hit is None:
            if self.ctx.session.resolved.get("cancel_words") and self.pool:
                return self._ask(self.pool, "no_number", number=number)  # «26110010» — не «26110012»: такого нет, есть эти
            return None  # такого номера нет — обычное «не нашёл»
        rest = re.sub(rf"(?<!\d){number}(?!\d)", " ", low, count=1)
        pieces = undo.parts(low)
        if undo.joined(low) and len(pieces) > 1:
            # «отмени 176 и депозит»: рядом с номером назван ещё один документ
            others = [p for p in pieces if not re.search(rf"(?<!\d){number}(?!\d)", p)]
            extra = [x.both() for x in [await self._named(p, amounts=False) for p in others] if x.sets]
            more = [h[0] for h in extra if len(h) == 1 and h[0].id != hit.id]
            if more:
                return Target(list({d.id: d for d in (hit, *more)}.values()), self.ev)
        named = await self._named(rest, amounts=False)
        if named.payee_said and (hit.payee is None or hit.payee.id not in named.ids) and hit.status in EDITABLE_STATUSES:
            return self._ask([hit, *named.by_payee], "contradiction")
        return Target([hit], self.ev)  # номер назван прямо: исполненный — честный ответ про этот номер

    async def _several(self, low: str, several: str) -> Target | OpResult | None:
        """«оба», «все черновики», «последние два», «все, кроме савицкого»."""
        head, rest = undo.excepted(low)
        named = await self._named(head, order=False, amounts=False)
        rows = named.both() if named.sets else list(self.pool)
        if rest:
            gone = set(undo.numbers(rest, [d.number for d in self.docs]))
            out = [d for d in rows if d.number in gone]
            if not out:
                besides = [x for x in [await self._named(p) for p in (undo.parts(rest) or [rest])] if x.sets]
                out = [d for x in besides for d in x.both()]
            if not out:
                return self._question(rows)
            rows = [d for d in rows if d.id not in {x.id for x in out}]
            self.kept = out
        view = self.ctx.session
        if several == "rest":
            before = [d for d in self.pool if d.id in view.cancel_offer]
            rows = before or rows
            return self._sure(rows) if rows else None
        if several == "both":
            if len(rows) != 2:
                fresh = [d for d in rows if d.id in view.prepared]
                shown = [d for d in rows if d.id in view.offered or any(s.id == d.id for s in view.shown)]
                talked = [d for d in rows if d.id in view.drafts]
                rows = next((x for x in (fresh, shown, talked) if len(x) == 2), rows)
            if len(rows) != 2:
                return self._question(rows)
        elif several == "all":
            return self._sure(rows) if len(rows) > 1 else Target(rows, self.ev, kept=self.kept) if rows else None
        else:
            if len(rows) < int(several):
                return self._question(rows)
            rows = rows[: int(several)]
        return Target(rows, self.ev) if rows else None

    def _sure(self, rows: list[Document]) -> OpResult:
        """Отменить сразу несколько — по слову человека, но сначала список: «Отменить все три?»."""
        key = "rest_one" if len(rows) == 1 else "sure_except" if self.kept else "sure"
        asked = self._ask(rows, key, count=str(len(rows)), kept="; ".join(row(d) for d in self.kept))
        for d in self.kept:
            note(self.ctx.facts, d, step=self.ctx.step_id, event=self.ev)
        assert asked.clarification is not None
        if len(rows) > 1:
            self.ctx.facts.text(texts.label("unsigned_count"), str(len(rows)), step=self.ctx.step_id, event=self.ev)
            label = texts.t("clarify.cancel.all", count=str(len(rows)))
            asked.clarification.options.insert(0, Option(id="all", label=label, payload={"document_ids": [d.id for d in rows]}))
        return asked

    def _question(self, rows: list[Document]) -> OpResult | None:
        return self._ask(rows or self.pool, "several") if rows or self.pool else None

    async def _named(self, low: str, *, amounts: bool = True, order: bool = True) -> _Named:
        out = _Named(self.pool)
        if amounts:
            said = [a for a in takeback.amounts(low) if a > 0]
            out.by_amount = [d for d in self.pool if d.amount in said] if said else None
        out.by_order = self._order(low) if order else None
        kinds = [(types, detail) for rx, types, detail in KINDS if rx.search(low)]
        generic = PAYMENTS if PAYMENT_WORD_RE.search(low) else REQUESTS if REQUEST_WORD_RE.search(low) else frozenset()
        found = [d for d in self.pool if any(fits(d, types, detail) for types, detail in kinds)]
        out.kind_missing = bool(kinds) and not found
        if not found and generic:
            some = [d for d in self.pool if d.type in generic]
            found = some if some and len(some) < len(self.pool) else []
        out.by_kind = found or None
        await self._payee(low, out)
        return out

    def _order(self, low: str) -> list[Document] | None:
        got = references.ordinal(low)
        if got is None or len(self.pool) < 2 or re.search(r"(?:перв|втор|трет)\w*\s+раз", low):
            return None
        n = got[0]
        if n < 0 and self.ctx.session.resolved.get("cancel_words"):
            return None  # «последний» в ответ на список — последний в нём или самый новый? не угадываем
        if n == -1:
            return [self.pool[0]]  # «последний» — тот, что подготовили последним
        if n == -2:
            return [self.pool[1]]
        return [self.pool[n]] if n < len(self.pool) else []

    async def _payee(self, low: str, out: _Named) -> None:
        """Кто назван: точно или с опечаткой — по справочнику; с двумя опечатками — только среди получателей неподписанных;
        «арендодателю» — по метке. Слова модели принимаются, только если они есть в просьбе."""
        ctx = self.ctx
        try:
            book = await ctx.gw.directory()
        except BankError:
            book = []
        waiting = {d.payee.id: d for d in self.pool if d.payee is not None}
        found = [m for m in payees.mentions(low, book) if not _is_kind_word(low[m.start : m.end])]
        ids = {cp.id for m in found for cp in m.cps}
        titles = [m.cps[0].name for m in found if m.cps]
        if not ids:
            for doc in waiting.values():
                if _looks_like(low, doc.payee.name):  # type: ignore[union-attr]
                    ids.add(doc.payee.id)  # type: ignore[union-attr, arg-type]
                    titles.append(doc.payee.name)  # type: ignore[union-attr]
        if not ids and (alias := role_alias(low)) is not None and not any(rx.search(low) for rx, _, _ in KINDS):
            ids, titles = await self._found(alias, 0.0)
        if not ids and self.args.counterparty_query:
            query = ctx.labeler.unmask_text(self.args.counterparty_query)
            words = [w for w in re.findall(r"[а-яё]{4,}", query.lower()) if not _is_kind_word(w)]
            if any(_looks_like(low, w) for w in words):
                ids, titles = await self._found(query, 0.85)
        for doc in waiting.values():
            ctx.labeler.register_counterparty(doc.payee.name, doc.payee.unp, doc.payee.iban)  # type: ignore[union-attr]
        out.payee_said, out.ids = bool(ids), ids
        out.by_payee = [d for d in self.pool if d.payee is not None and d.payee.id in ids]
        out.title = clean_party_name(titles[0])[0] if titles else ""

    async def _found(self, query: str, score: float) -> tuple[set[str], list[str]]:
        try:
            rows = [m.counterparty for m in await self.ctx.gw.search_counterparties(query) if m.score >= score]
        except BankError:
            rows = []
        return {cp.id for cp in rows}, [cp.name for cp in rows]

    def _unnamed(self, low: str) -> Target | OpResult | None:
        """Ничего не названо: отказ от карточки — она; «его» — документ, о котором речь; дальше — единственный или вопрос."""
        view = self.ctx.session
        refused = next((d for d in self.pool if d.id == view.refused), None)
        if refused is not None:
            return Target([refused], self.ev, refused=True)
        focus = next((d for d in self.docs if d.id == view.last_document_id), None)
        if THEM_RE.search(low) and len(view.prepared) > 1:
            mine = [d for d in self.pool if d.id in view.prepared]
            if mine:
                return Target(mine, self.ev)  # «убери их» сразу после двух карточек
        if THIS_RE.search(low) and focus is not None:
            if focus.status in EDITABLE_STATUSES or not self.pool:
                return Target([focus], self.ev)
            return self._ask(self.pool, "done", number=focus.number, status=_status(focus))
        fresh = next((d for d in self.pool if d.id == view.just_prepared), None)
        if fresh is not None:
            return Target([fresh], self.ev)
        if not self.pool:
            return None
        if focus is not None and focus.status not in EDITABLE_STATUSES and focus.id in view.drafts:
            return self._ask(self.pool, "done", number=focus.number, status=_status(focus))
        return Target(self.pool[:1], self.ev) if len(self.pool) == 1 else self._ask(self.pool, "several")

    def _ask(self, rows: list[Document], why: str, **values: str) -> OpResult:
        ctx = self.ctx
        unique = list({d.id: d for d in rows}.values())[:ROWS]
        for d in unique:
            if d.payee is not None:
                ctx.labeler.register_counterparty(d.payee.name, d.payee.unp, d.payee.iban)
        ctx.session.cancel_offer[:] = [d.id for d in rows]
        options = [option(d, n) for n, d in enumerate(unique, start=1)]
        options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
        question = texts.t(f"clarify.cancel.{why}", **values)
        return OpResult(
            status="clarification", brief=question,
            clarification=Clarification(topic="reference", question=question, reason=texts.t("clarify.cancel.why"), options=options,
                                        operation="cancel_document"),
        )  # fmt: skip


def offer(ctx: OpContext, target: Target | OpResult | None, number: str | None) -> OpResult:
    """Отменить просят не приказом — рядом с другим делом («…и отмени 166») или вопросом («его ещё можно отменить?»): код не
    отменяет, а спрашивает кнопкой."""
    how = ctx.session.ask_cancel
    no = Option(id="no", label=texts.t("clarify.cancel.no"), payload={"action": "kept"})
    if isinstance(target, OpResult):
        if target.clarification is not None:
            first = texts.t(f"clarify.cancel.{how}_which") if how == "aside" else target.clarification.question
            target.clarification.question = target.brief = first
            target.clarification.options = [*(o for o in target.clarification.options if o.id != "other"), no]
        return target
    docs = target.docs if target is not None else []
    waiting = [d for d in docs if d.status in EDITABLE_STATUSES]
    done = [d for d in docs if d.status not in EDITABLE_STATUSES]
    lines = []
    for d in done:
        ctx.facts.text(texts.label("doc_number"), d.number, step=ctx.step_id, event=ctx.gw.last_event_id)
        lines.append(texts.t(f"clarify.cancel.{how}_done", number=d.number, status=_status(d)))
    for n in [*(target.missing if target is not None else []), *([] if docs or target is not None or not number else [number])]:
        ctx.facts.text(texts.label("doc_number"), n, step=ctx.step_id, event=ctx.gw.last_event_id)
        lines.append(texts.t("clarify.cancel.aside_missing", number=n))
    if not waiting:
        lines = lines or [texts.t("clarify.cancel.nothing")]
        return OpResult(brief=lines[0], summary_lines=lines, summary_key="answer")
    for d in waiting:
        if d.payee is not None:
            ctx.labeler.register_counterparty(d.payee.name, d.payee.unp, d.payee.iban)
        note(ctx.facts, d, step=ctx.step_id, event=ctx.gw.last_event_id)
    if len(waiting) == 1:
        d = waiting[0]
        question = texts.t(f"clarify.cancel.{how}_one", number=d.number, document=row(d))
        options = [Option(id="yes", label=texts.t("clarify.cancel.yes", number=d.number), payload={"document_id": d.id}), no]
    else:
        ctx.facts.text(texts.label("unsigned_count"), str(len(waiting)), step=ctx.step_id, event=ctx.gw.last_event_id)
        question = texts.t(f"clarify.cancel.{how}_many", documents="; ".join(row(d) for d in waiting[:4]))
        every = Option(id="all", label=texts.t("clarify.cancel.all", count=str(len(waiting))), payload={"document_ids": [d.id for d in waiting]})
        options = [every, *(option(d, n) for n, d in enumerate(waiting[:ROWS], start=1)), no]
    ctx.session.cancel_offer[:] = [d.id for d in waiting]
    question = " ".join([*lines, question])
    return OpResult(
        status="clarification", brief=question,
        clarification=Clarification(topic="reference", question=question, reason=texts.t(f"clarify.cancel.{how}_why"), options=options, operation="cancel_document"),
    )  # fmt: skip


def _is_kind_word(words: str) -> bool:
    low = references.spoken(words)
    return any(rx.search(low) for rx, _, _ in KINDS) or bool(PAYMENT_WORD_RE.search(low)) or bool(REQUEST_WORD_RE.search(low))


def _looks_like(message: str, name: str) -> bool:
    """Слово просьбы похоже на слово названия: «технонструмнт» — «ТехноИнструмент». Короткие слова не сравниваются."""
    words = re.findall(r"[а-я]{6,}", references.spoken(message))
    quoted = re.findall(r"[«„\"]([^»“\"]+)[»“\"]", name) or [name]
    parts = [p for q in quoted for p in re.findall(r"[а-я]{6,}", references.spoken(q))]
    return any(w[0] == p[0] and SequenceMatcher(None, w, p).ratio() >= 0.8 for w in words if not _is_kind_word(w) for p in parts)


def _status(doc: Document) -> str:
    return texts.t_or(f"doc_status.{doc.status.value}.label", doc.status.value).lower()


def row(doc: Document) -> str:
    """«№ 164 — 1 120,00 BYN, ООО „ТехноИнструмент“»."""
    to_others = doc.type in ("payment_order", "payment_schedule", "payment_template", "counterparty_card", "invoice_issue")
    payee = clean_party_name(doc.payee.name)[0] if doc.payee is not None and (to_others or not doc.title) else ""
    what = [format_money(doc.amount, doc.currency) if doc.amount is not None else "", payee or kind_name(doc)]
    return " — ".join(x for x in (f"№ {doc.number}", ", ".join(x for x in what if x)) if x)


def note(facts: Any, doc: Any, *, step: str | None, event: str | None) -> None:
    """Числа строки списка — в журнал запроса: номер, сумма, у карты — её название с номером и лимитом."""
    facts.text(texts.label("doc_number"), doc.number, step=step, event=event)
    if doc.amount is not None:
        facts.money(texts.label("doc_amount"), doc.amount, doc.currency, step=step, event=event)
    if doc.type == "card_action" and doc.title:
        facts.text(texts.label("card"), doc.title, step=step, event=event)


def kind_name(doc: Any) -> str:
    """Вид документа словом: «Справка», а не «Заявка»; «Блокировка карты», а не «Действие с картой»."""
    details = getattr(doc, "details", None) or {}
    if doc.type == "card_action" and "••" in (doc.title or ""):
        return doc.title  # «Лимит карты •• 7302: 500,00 BYN в день» — название документа у банка: то же, что на карточке (А13)
    action = str(details.get("action") or "") if doc.type == "card_action" else ""
    if action and texts.has(f"clarify.cancel.card_{action}"):
        return texts.t(f"clarify.cancel.card_{action}")
    if doc.type == "request" and str(details.get("kind") or "").startswith("certificate"):
        return texts.t("clarify.cancel.certificate")  # в другом банке справка называется «обращение», а человек заказывал справку
    word = doc_words.forms(doc)["nom"]
    return word[:1].upper() + word[1:]


def option(doc: Document, n: int) -> Option:
    """Вариант вопроса, подсказкой — вид и дата."""
    hint = ", ".join(x for x in (doc.title or "", format_date(doc.created_at.date())) if x)
    return Option(id=f"o{n}", label=row(doc), hint=hint, payload={"document_id": doc.id})


def kind_words(doc: Any) -> str:
    """Как ещё называют документ этого вида — регулярное выражение (для отказа «не надо мне депозит»)."""
    words = [rf"[а-я]*(?:{rx.pattern})[а-я]*" for rx, types, detail in KINDS if fits(doc, types, detail)]
    return "|".join([*words, *([DEEDS[doc.type]] if doc.type in DEEDS else [])])
