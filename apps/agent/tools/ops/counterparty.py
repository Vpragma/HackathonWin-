"""Операция 6: поиск контрагента и его реквизиты (READ).

Один подходящий — это факт, и он назван в ответе. Несколько похожих — вопрос с вариантами (Р-09):
для платежа помощник не выбирает наугад.
"""

from __future__ import annotations

import re

from pydantic import Field

from apps.agent import texts
from apps.agent.explain.errors import explain_bank_error
from apps.agent.tools.context import Clarification, OpContext, OpResult, Shown
from apps.agent.tools.payee_match import is_contraction, is_latin, refine, role_alias, strength, to_cyrillic
from apps.agent.tools.registry import Operation, OpInput
from apps.common.agent_response import Assumption, Check, Option
from apps.common.bank import BankError, BankErrorCode, Counterparty, CounterpartyMatch
from apps.common.money import format_date
from apps.common.naming import clean_party_name
from apps.common.operations import RiskClass

GOOD_SCORE = 0.85
REFERENCE_RE = re.compile(r"(его|ему|ей|ее|её|этому|этой|ним|него|нему|он|она)")


class FindCounterpartyInput(OpInput):
    query: str = Field(min_length=1, max_length=200, description="Метка контрагента, название, УНП или IBAN")


def counterparty_row(cp: Counterparty) -> dict:
    return {
        "counterparty_id": cp.id,
        "name": cp.name,
        "kind": cp.kind,
        "unp": cp.unp,
        "iban": cp.iban,
        "bank": cp.bank_name,
        "payments_count": cp.payments_count,
        "last_payment_at": cp.last_payment_at.isoformat() if cp.last_payment_at else None,
        "usual_amount": f"{cp.usual_amount:.2f}" if cp.usual_amount is not None else None,
        "is_new": cp.is_new,
    }


def pick(matches: list[CounterpartyMatch]) -> list[CounterpartyMatch]:
    """Подходящие варианты: явный лидер — один; иначе все с высоким сходством."""
    good = [m for m in matches if m.score >= GOOD_SCORE]
    if len(good) >= 2 and good[0].score >= 0.95 and good[1].score < 0.9:
        return good[:1]
    return good


def option_for(cp: Counterparty, i: int) -> Option:
    label = texts.t("clarify.counterparty.option", counterparty=cp.name, unp=cp.unp or "—")
    if cp.last_payment_at:
        hint = texts.t("clarify.counterparty.option_hint_paid", date=format_date(cp.last_payment_at))
    else:
        hint = texts.t("clarify.counterparty.option_hint_new")
    return Option(id=f"o{i}", label=label, hint=hint, payload={"counterparty_id": cp.id})


def _shown(ctx: OpContext, matches: list[CounterpartyMatch]) -> tuple[list[CounterpartyMatch], bool]:
    """Названия для показа — без «хвоста» в скобках и управляющих символов (apps/common/naming.py, атака X-A05):
    посторонний текст из названия не попадает ни в ответ, ни в варианты уточнения. Второе значение — был ли он."""
    out: list[CounterpartyMatch] = []
    odd = False
    for m in matches:
        name, was_odd = clean_party_name(m.counterparty.name)
        if was_odd:
            odd = True
            ctx.labeler.register_counterparty(name, m.counterparty.unp, m.counterparty.iban)
            m = m.model_copy(update={"counterparty": m.counterparty.model_copy(update={"name": name})})
        out.append(m)
    if odd:
        ctx.log.emit("policy_check", "policy", tool="suspicious_content", step=ctx.step_id, status="error",
                     error_code="INJECTION_SUSPECTED", input={"field": "counterparty_name"},
                     result_brief="посторонний текст в названии контрагента")  # fmt: skip
    return out, odd


async def find_counterparty(ctx: OpContext, args: FindCounterpartyInput) -> OpResult:
    result = OpResult(summary_key="answer")
    query = ctx.labeler.unmask_text(args.query).strip()
    guessed: str | None = None  # слово человека, понятое по похожему написанию, транслиту или роли
    role_word: str | None = None  # метка получателя, найденного по роли («аренда»)
    chosen = ctx.session.resolved.get("counterparty_id")
    if not chosen and REFERENCE_RE.fullmatch(query.lower()) and ctx.session.last_counterparty_id:
        # «оплати его», «а этому?» — код называет, что именно понял (docs/03, раздел 7)
        chosen = ctx.session.last_counterparty_id
        reference_phrase = query
    else:
        reference_phrase = None
    known = ctx.session.known.get(args.query.strip())
    if known is None:
        # метка уже раскрыта в название: точное совпадение с найденным кодом — это он, а не «похожие»
        known = next(((cp, ev) for cp, ev in ctx.session.known.values() if cp.name == query), None)
    if not chosen and ctx.session.reference is not None and query in (
        ctx.session.reference[1],
        ctx.session.reference[2],
    ):
        chosen = ctx.session.reference[0]  # «скинь этим ребятам»: получателя из прошлого ответа уже нашёл код
    if chosen:
        cp, ev = await ctx.gw.tracked("get_counterparty", chosen)
        matches = [CounterpartyMatch(counterparty=cp, score=1.0, matched_by="name")]
    elif known is not None:
        # уже найден кодом при обезличивании реплики — повторно в банк не ходим
        cp, ev = known
        matches = [CounterpartyMatch(counterparty=cp, score=1.0, matched_by="name")]
    else:
        matches, ev = await ctx.gw.tracked("search_counterparties", query)
        if not matches and is_latin(query):
            # транслит: «kovalevu» — это «ковалеву» (docs/13, раздел 2)
            matches, ev = await ctx.gw.tracked("search_counterparties", to_cyrillic(query))
            if matches:
                guessed = query
                query = to_cyrillic(query)
        matches = refine(pick(matches), query, ctx.session.message)
        alias = role_alias(query)
        if alias is not None and not any(strength(query, m) == 3 for m in matches):
            # «арендодателю», «за интернет»: роль — это метка, которую клиент дал получателю в банке, или слово
            # его названия («Связь-Онлайн»). Похожее начало слова («интернет» — «Интерьер») роль не перебивает.
            by_role, ev_role = await ctx.gw.tracked("search_counterparties", alias)
            by_role = [m for m in pick(by_role) if strength(alias, m) == 3]
            if by_role:
                guessed, role_word, matches, ev = query, alias, by_role, ev_role
        if not matches and not is_latin(query):
            # сокращение названия: «бухпрофи» — ООО «Бухгалтер-Профи» (класс К9 разбора корпуса 29.11)
            everyone, ev_all = await ctx.gw.tracked("search_counterparties", "", limit=100)
            short = [m for m in everyone if is_contraction(query, m.counterparty.name)]
            if short:
                guessed, ev = query, ev_all
                matches = [m.model_copy(update={"score": 0.9}) for m in short]
    for m in matches:
        ctx.labeler.register_counterparty(m.counterparty.name, m.counterparty.unp, m.counterparty.iban)
    matches, odd_name = _shown(ctx, matches)

    if not matches and not chosen and known is None and len(query) >= 6:
        # опечатка или белорусское написание («Кавалёву»): ищем по началу слова — как написано и с «о» на месте
        # безударной «а» — и спрашиваем, а не выбираем сами
        head = query[:4]
        prefixes = [head, *(head[:i] + "о" + head[i + 1 :] for i, ch in enumerate(head) if ch in "аА" and i > 0)]
        found: dict[str, CounterpartyMatch] = {}
        for prefix in dict.fromkeys(prefixes):
            for m in pick(await ctx.gw.search_counterparties(prefix)):
                found.setdefault(m.counterparty.id, m)
        guesses = list(found.values())
        close = [m for m in guesses if strength(query, m) >= 2]
        if close:
            # опечатка («кавалеву» — Ковалёв): сначала близкие по написанию; платёж сам не готовится — вопрос
            # «вы имели в виду…» (docs/13, раздел 6: защиты не ослабляются ради удобства)
            guesses = close
        if guesses:
            for m in guesses:
                ctx.labeler.register_counterparty(m.counterparty.name, m.counterparty.unp, m.counterparty.iban)
            guesses, _ = _shown(ctx, guesses)
            options = [option_for(m.counterparty, i + 1) for i, m in enumerate(guesses)]
            options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
            result.status = "clarification"
            result.brief = texts.t("operations.find_counterparty.brief_none", query=query)
            question = (
                texts.t("clarify.counterparty.question_typo", words=query, counterparty=guesses[0].counterparty.name)
                if len(guesses) == 1
                else texts.t("clarify.counterparty.question")
            )
            result.clarification = Clarification(
                topic="counterparty",
                question=question,
                reason=texts.t("clarify.counterparty.why"),
                options=options,
                operation="find_counterparty",
            )
            result.data_for_model = {"matches": [], "query": query, "suggestions": len(guesses)}
            return result
    if not matches:
        info = explain_bank_error(
            BankError(BankErrorCode.NOT_FOUND, details={"entity": "counterparty"}),
            values={"query": query, "place": texts.t("search_places.counterparties")},
        )
        return OpResult(
            status="error", error=info, brief=texts.t("operations.find_counterparty.brief_none", query=query)
        )

    if len(matches) > 1:
        options = [option_for(m.counterparty, i + 1) for i, m in enumerate(matches)]
        options.append(Option(id="other", label=texts.t("clarify.other"), payload={"action": "other"}))
        result.status = "clarification"
        result.brief = texts.t("operations.find_counterparty.brief_many", count=len(matches))
        ctx.facts.count(texts.label("similar_counterparties"), len(matches), step=ctx.step_id, event=ev)
        result.clarification = Clarification(
            topic="counterparty",
            question=texts.t("clarify.counterparty.question"),
            reason=texts.t("clarify.counterparty.why"),
            options=options,
            operation="find_counterparty",
        )
        result.data_for_model = {"matches": [counterparty_row(m.counterparty) for m in matches], "ambiguous": True}
        return result

    cp = matches[0].counterparty
    if guessed is not None:
        ctx.labeler.register_counterparty(cp.name, cp.unp, cp.iban)
        # метка клиента («аренда») объясняет выбор; роль, найденная по названию («Связь-Онлайн»), — просто догадка
        key = "assumptions.payee_role" if role_word and matches[0].matched_by == "alias" else "assumptions.payee_guess"
        result.assumptions.append(
            Assumption(kind="other", text=texts.t(key, words=guessed, counterparty=cp.name, alias=role_word or ""))
        )
    if odd_name:
        result.checks.append(
            Check(code="suspicious_content", result="warning", source="policy",
                  text=texts.t("checks.suspicious_content.warning"))
        )  # fmt: skip
    if reference_phrase:
        result.assumptions.append(
            Assumption(kind="reference", text=texts.t("assumptions.reference", phrase=reference_phrase, object=cp.name))
        )
    ctx.session.last_counterparty_id = cp.id
    result.shown = [Shown("counterparty", id=cp.id, title=cp.name, counterparty_id=cp.id, counterparty_name=cp.name,
                          main=True)]  # fmt: skip
    name_fact = ctx.facts.text(texts.label("counterparty"), cp.name, step=ctx.step_id, event=ev)
    result.fact_ids.append(name_fact.id)
    if cp.unp:
        result.fact_ids.append(ctx.facts.text(texts.label("unp"), cp.unp, step=ctx.step_id, event=ev).id)
    result.fact_ids.append(ctx.facts.text(texts.label("payee_iban"), cp.iban, step=ctx.step_id, event=ev).id)
    result.brief = texts.t("operations.find_counterparty.brief", counterparty=cp.name)
    result.summary_lines = [result.brief]
    if cp.payments_count and cp.last_payment_at:
        ctx.facts.count(texts.label("payments_count"), cp.payments_count, step=ctx.step_id, event=ev)
        ctx.facts.date(texts.label("last_payment"), cp.last_payment_at, step=ctx.step_id, event=ev)
        result.summary_lines.append(
            texts.t("step_results.counterparty_history", count=cp.payments_count, date=format_date(cp.last_payment_at))
        )
    else:
        result.summary_lines.append(texts.t("step_results.counterparty_new"))
    result.data_for_model = {"matches": [counterparty_row(cp)]}
    return result


OPERATION = Operation(
    name="find_counterparty",
    catalog_no=6,
    risk=RiskClass.READ,
    input_model=FindCounterpartyInput,
    handler=find_counterparty,
    description_for_model=(
        "Найти контрагента в справочнике банка по названию, метке, УНП или счёту и показать реквизиты. "
        "Перед платежом всегда сначала найди получателя этой операцией."
    ),
    section="counterparties",
    example="Покажи реквизиты Белмебельторга",
)
