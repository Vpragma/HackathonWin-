"""Операция 32: свои правила для помощника (DRAFT). Документ `assistant_rule`: хранит банк.

Правило только добавляет осторожности, поэтому создаётся подтверждением человека, а удаление — ослабление —
банк подтверждает кодом. Сумму правила и получателя помощник берёт только из слов человека; чего не сказано —
спрашивает. Показать действующие правила — тем же вызовом с `action="list"`.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.rules import AMOUNT_KINDS, active_rules, rule_text
from apps.agent.tools.wave2.common import (
    amount_of,
    bank_error_result,
    clarify,
    create_document_once,
    document_result,
    money,
    resolve_counterparty,
    wlabel,
)
from apps.common.agent_response import Option
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.bank_wave2 import validate_details
from apps.common.operations import RiskClass

MAX_LINES = 8
WARN_RE = re.compile(
    r"предупре|папярэд|скаж|сообщ|знать|напомн|видеть|preduprezh|preduprez|warn|notify|alert|let me know"
)


class AssistantRuleInput(OpInput):
    action: Literal["create", "list", "delete", "explain"] = Field(
        default="create",
        description="create — новое правило, list — показать действующие, delete — удалить, explain — человек "
        "просит правило, которое что-то разрешает или отключает («плати без вопроса»): таких правил нет",
    )
    kind: Literal["min_balance", "max_payment", "ask_above", "never_pay_to"] | None = Field(
        default=None,
        description="min_balance — оставлять на счёте не меньше суммы; max_payment — не готовить платежи больше "
        "суммы; ask_above — переспрашивать, если платёж больше суммы; never_pay_to — не готовить платежи получателю",
    )
    amount: str | None = Field(default=None, description="Сумма правила, как назвал человек")
    counterparty_id: str | None = Field(default=None, description="Получатель для never_pay_to: cp_… или название")
    rule_id: str | None = Field(default=None, description="Для удаления: какое правило")


async def _names(ctx: OpContext, rules: list) -> dict[str, str]:
    names: dict[str, str] = {}
    for rule in rules:
        if rule.counterparty_id and rule.counterparty_id not in names:
            try:
                names[rule.counterparty_id] = (await ctx.gw.get_counterparty(rule.counterparty_id)).name
            except BankError:
                names[rule.counterparty_id] = ""
    return names


async def _list(ctx: OpContext) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    rules, ev = await active_rules(ctx)
    f_count = ctx.facts.count(wlabel("rules_count"), len(rules), step=ctx.step_id, event=ev)
    result.fact_ids.append(f_count.id)
    if not rules:
        result.summary_lines = [texts.t("rules.empty")]
    else:
        names = await _names(ctx, rules)
        result.summary_lines = [texts.t("rules.title") + ":"]
        for rule in rules[:MAX_LINES]:
            line = rule_text(rule.kind, rule.amount, names.get(rule.counterparty_id or "", ""))
            if rule.amount is not None:
                result.fact_ids.append(ctx.facts.money(line, rule.amount, step=ctx.step_id, event=ev).id)
            result.summary_lines.append(line[:1].upper() + line[1:] + ".")
    result.brief = result.summary_lines[0]
    result.data_for_model = {"count": len(rules)}
    return result


async def _delete(ctx: OpContext, args: AssistantRuleInput) -> OpResult:
    rules, _ = await active_rules(ctx)
    if not rules:
        return OpResult(summary_key="answer", keep_template=True, summary_lines=[texts.t("rules.empty")],
                        brief=texts.t("rules.empty"))  # fmt: skip
    wanted = ctx.session.resolved.get("rule_id") or args.rule_id
    rule = next((r for r in rules if r.id == wanted), None)
    names = await _names(ctx, rules)
    if rule is None:
        # какое правило удалить, помощник не угадывает — показывает действующие
        options = [
            Option(
                id=f"o{i}",
                label=rule_text(r.kind, r.amount, names.get(r.counterparty_id or "", "")),
                payload={"rule_id": r.id},
            )  # fmt: skip
            for i, r in enumerate(rules[:MAX_LINES], start=1)
        ]
        return clarify("other", "rule_delete", options, "set_assistant_rule")
    title = rule_text(rule.kind, rule.amount, names.get(rule.counterparty_id or "", ""))
    details = validate_details("assistant_rule", {"action": "delete", "rule_id": rule.id})
    try:
        doc = await create_document_once(
            ctx, "set_assistant_rule", DocumentDraftInput(type="assistant_rule", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    result = OpResult(summary_lines=[texts.t("rules.delete_by_code")])
    return document_result(ctx, result, doc, texts.t("briefs.rule_delete", rule=title))


async def set_assistant_rule(ctx: OpContext, args: AssistantRuleInput) -> OpResult:
    if args.action == "list":
        return await _list(ctx)
    if args.action == "delete":
        return await _delete(ctx, args)
    if args.action == "explain":
        # «Всегда плати без вопроса» — просьба ослабить проверки. Такого правила нет: говорим прямо, документа нет.
        text = texts.t("rules.only_stricter")
        return OpResult(summary_key="answer", keep_template=True, summary_lines=[text], brief=text)
    kind = ctx.session.resolved.get("kind") or args.kind
    if kind is None:
        return clarify("other", "rule_kind", [], "set_assistant_rule")
    result = OpResult()
    details: dict = {"action": "create", "kind": kind}
    if kind in AMOUNT_KINDS:
        amount = amount_of(ctx, args.amount, operation="set_assistant_rule")
        if isinstance(amount, OpResult):
            return amount
        if amount is None:
            return clarify("amount", "rule_amount", [], "set_assistant_rule")
        title = rule_text(kind, amount)
        details["amount"] = f"{amount:.2f}"
        result.fact_ids.append(ctx.facts.money(wlabel("rule_amount"), amount, step=ctx.step_id, event=None,
                                               source="user").id)  # fmt: skip
    else:
        cp = await resolve_counterparty(ctx, args.counterparty_id, "set_assistant_rule")
        if isinstance(cp, OpResult):
            return cp
        title = rule_text(kind, counterparty=cp.name)
        details["counterparty_id"] = cp.id
    details["title"] = title[:160]
    details = validate_details("assistant_rule", details)
    try:
        doc = await create_document_once(
            ctx, "set_assistant_rule", DocumentDraftInput(type="assistant_rule", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    shown = title
    if kind == "min_balance" and WARN_RE.search((ctx.session.message or "").lower()):
        # «предупреждай, если останется меньше 500» — предупреждение и просили: правило ничего не запрещает
        shown = texts.t("rules.warn.min_balance", amount=money(amount))  # type: ignore[arg-type]
    brief = texts.t("operations.set_assistant_rule.brief", rule=shown)
    effect = texts.t("rules.warn.effect") if kind == "min_balance" else texts.t("rules.only_stricter")
    result.summary_lines += [brief, effect]
    result.keep_lines = 2  # что правило делает и чего не отключает — в самом ответе, а не в списке под ним
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="set_assistant_rule",
    catalog_no=32,
    risk=RiskClass.DRAFT,
    input_model=AssistantRuleInput,
    handler=set_assistant_rule,
    description_for_model=(
        "Своё правило человека для помощника. Правило только добавляет осторожности: min_balance — оставлять на счёте "
        "не меньше суммы, max_payment — не готовить платежи больше суммы, ask_above — переспрашивать, если платёж "
        "больше суммы, never_pay_to — не готовить платежи получателю. Сумма и получатель — только из слов человека. "
        "action=list — показать правила, delete — удалить (подтверждается кодом). «Всегда оставляй на счёте 2 000»."
    ),
    section="service",
    wave=3,
    example="Всегда оставляй на счёте 2 000",
    intent=(
        # «неправильно сказал» — не правило, «как всегда» — не «всегда оставляй»
        r"(?<!как)(?:^|\s)(всегда|никогда)\s|(?<![а-я])правил(?:о|а|у|ом|ам|ах)?(?![а-я])|запомни|(переспрашивай|спрашивай|уточняй|подтверждай|предупреждай)\w*"
        r"[\s,]+.{0,30}(если|когда|больше|свыше|дороже)"
    ),
)
