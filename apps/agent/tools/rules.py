"""Свои правила человека для помощника (операция 32, Р-41, Р-44): общее для платежа и для самой операции.

Правило может только добавить осторожности: оставить остаток, ограничить сумму, переспросить или не платить
получателю. Отключить проверки правилом нельзя — таких видов в контракте банка нет. Правила хранит банк
(документ `assistant_rule`): создаёт их человек подтверждением в банке, а не помощник и не модель.

Здесь правило срабатывает как ещё одна строка в карточке подписи: «Сработало ваше правило: …». Платёж оно не
подписывает и не отменяет — решает человек.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from apps.agent import texts
from apps.agent.tools.context import OpContext
from apps.common.agent_response import Check
from apps.common.bank import BankError, Counterparty, DocStatus
from apps.common.bank_wave2 import RULE_STRICTEST
from apps.common.money import format_money, parse_amount

AMOUNT_KINDS = ("min_balance", "max_payment", "ask_above")


@dataclass(frozen=True)
class UserRule:
    id: str
    kind: str
    amount: Decimal | None
    counterparty_id: str | None
    title: str


def rule_text(kind: str, amount: Decimal | None = None, counterparty: str = "") -> str:
    """Правило словами: «оставлять на счёте не меньше 2 000,00 BYN»."""
    return texts.t(f"rules.kinds.{kind}", amount=format_money(amount) if amount is not None else "",
                   counterparty=counterparty)  # fmt: skip


def _rule_of(doc: Any) -> UserRule | None:
    d = doc.details or {}
    if d.get("action", "create") != "create" or d.get("deleted_at") or d.get("active") is False:
        return None
    kind = str(d.get("kind") or "")
    if kind not in RULE_STRICTEST:
        return None
    amount = parse_amount(str(d["amount"])) if d.get("amount") not in (None, "") else None
    return UserRule(id=doc.id, kind=kind, amount=amount, counterparty_id=d.get("counterparty_id"),
                    title=str(d.get("title") or ""))  # fmt: skip


async def active_rules(ctx: OpContext) -> tuple[list[UserRule], str | None]:
    """Действующие правила человека — подтверждённые им документы банка."""
    docs, ev = await ctx.gw.tracked("list_documents_by_type", "assistant_rule", status=DocStatus.EXECUTED, limit=100)
    rules = [r for r in (_rule_of(doc) for doc in docs) if r is not None]
    return rules, ev


def strictest(rules: list[UserRule]) -> dict[str, Decimal]:
    """Из правил одного вида действует самое строгое (`RULE_STRICTEST`): новое правило старое не ослабляет."""
    out: dict[str, Decimal] = {}
    for kind in AMOUNT_KINDS:
        amounts = [r.amount for r in rules if r.kind == kind and r.amount is not None]
        if amounts:
            out[kind] = max(amounts) if RULE_STRICTEST[kind] == "max" else min(amounts)
    return out


async def rule_checks(ctx: OpContext, cp: Counterparty, amount: Decimal, available_after: Decimal) -> list[Check]:
    """Какие правила человека задевает этот платёж. Пусто — правил нет или платёж в них укладывается."""
    try:
        rules, _ = await active_rules(ctx)
    except (BankError, AttributeError):
        # правила прочитать не удалось — платёж готовится как обычно, все остальные проверки на месте
        ctx.log.emit("policy_check", "policy", tool="user_rules", step=ctx.step_id, status="warning",
                     error_code="RULES_UNAVAILABLE", result_brief="не удалось прочитать правила человека")  # fmt: skip
        return []
    if not rules:
        return []
    limits = strictest(rules)
    hits: list[tuple[str, str, str]] = []  # (вид, правило словами, что именно задето)
    floor = limits.get("min_balance")
    if floor is not None and available_after < floor:
        hits.append(("min_balance", rule_text("min_balance", floor),
                     texts.t("rules.hits.min_balance", after=format_money(available_after))))  # fmt: skip
    for kind in ("max_payment", "ask_above"):
        ceiling = limits.get(kind)
        if ceiling is not None and amount > ceiling:
            hits.append((kind, rule_text(kind, ceiling), texts.t(f"rules.hits.{kind}", payment=format_money(amount))))
    if any(r.kind == "never_pay_to" and r.counterparty_id == cp.id for r in rules):
        hits.append(
            ("never_pay_to", rule_text("never_pay_to", counterparty=cp.name), texts.t("rules.hits.never_pay_to"))
        )
    checks: list[Check] = []
    for kind, rule, why in hits:
        ctx.log.emit(
            "policy_check",
            "policy",
            tool="user_rules",
            step=ctx.step_id,
            status="warning",
            error_code="USER_RULE",
            input={"kind": kind},
            result_brief=f"сработало правило человека: {kind}",
        )
        checks.append(Check(code=f"user_rule_{kind}", result="warning", source="policy",
                            text=f"{texts.t('rules.applied', rule=rule)} {why}"))  # fmt: skip
    return checks
