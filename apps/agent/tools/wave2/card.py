"""Операция 24: бизнес-карта — сведения, блокировка, разблокировка, дневной лимит (DRAFT).
Блокировку («чистую») человек подтверждает кнопкой, разблокировку и лимит — кодом: решает банк по типу (Р-36)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    amount_of,
    ask_amount,
    bank_error_result,
    clarify,
    create_document_once,
    document_result,
    last4,
    money,
    not_found,
    wlabel,
    wt,
)
from apps.common.agent_response import ErrorInfo, Option
from apps.common.bank import BankError, BankErrorCode, DocStatus, Document, DocumentDraftInput
from apps.common.operations import RiskClass


class ManageCardInput(OpInput):
    action: Literal["info", "block", "unblock", "set_limit"] = Field(
        default="info", description="info — сведения; block — заблокировать; unblock; set_limit — новый лимит"
    )
    card_id: str | None = Field(default=None, description="Карта card_…; одна карта — можно не указывать")
    new_limit: str | None = Field(default=None, description="Новый дневной лимит, как назвал человек")
    reason: str | None = Field(default=None, max_length=200, description="Причина блокировки: «потерял»")


async def manage_card(ctx: OpContext, args: ManageCardInput) -> OpResult:
    result = OpResult()
    cards, ev = await ctx.gw.tracked("list_cards")
    wanted = ctx.session.resolved.get("card_id") or args.card_id
    if wanted:
        cards = [c for c in cards if c.id == wanted]
        if not cards:
            return not_found("card")
    if not cards:
        return not_found("card")
    if len(cards) > 1:
        options = [Option(id=f"o{i}", label=f"{c.title} {c.masked_number}", payload={"card_id": c.id})
                   for i, c in enumerate(cards, start=1)]  # fmt: skip
        return clarify("other", "card", options, "manage_card")
    card = cards[0]
    step = ctx.step_id
    f_card = ctx.facts.text(wlabel("card"), card.masked_number, step=step, event=ev)
    f_status = ctx.facts.text(wlabel("card_status"), wt(f"card_status.{card.status}"), step=step, event=ev,
                              raw=card.status)  # fmt: skip
    result.fact_ids += [f_card.id, f_status.id]
    if card.daily_limit is not None:
        result.fact_ids.append(ctx.facts.money(wlabel("card_limit"), card.daily_limit, card.currency, step=step,
                                               event=ev).id)  # fmt: skip
    if args.action == "info":
        result.summary_key = "answer"
        result.brief = wt(
            "steps.card_info",
            card=card.masked_number,
            status=wt(f"card_status.{card.status}"),
            limit=money(card.daily_limit, card.currency) if card.daily_limit is not None else "—",
        )
        result.summary_lines.insert(0, result.brief)
        result.data_for_model = {"card_id": card.id, "status": card.status}
        return result
    already = {"unblock": "active", "block": "blocked"}.get(args.action)
    if already is not None and card.status == already:
        # «разблокируй карту», а она действует: заявки нет, а причина — словами про карту, а не «банк не принял
        # реквизиты» (корпус, H-342)
        what = wt(f"card_already.{args.action}", last4=last4(card.masked_number))
        return OpResult(
            status="error",
            brief=what,
            error=ErrorInfo(
                code=BankErrorCode.ALREADY_PROCESSED.value, what=what, why=wt(f"card_already.why_{args.action}")
            ),
        )
    details: dict = {"action": args.action, "card_id": card.id}
    if args.action == "block" and args.reason:
        details["reason"] = args.reason
    limit_text = ""
    if args.action == "set_limit":
        limit = amount_of(ctx, args.new_limit, operation="manage_card")
        if isinstance(limit, OpResult):
            return limit
        if limit is None:
            return ask_amount("manage_card", "question_card_limit")  # «поменяй лимит по карте» — на какой
        details["new_limit"] = f"{limit:.2f}"
        limit_text = money(limit, card.currency)
    same = await _waiting(ctx, details)
    try:
        # та же карта, то же действие, та же сумма ещё ждут подписи: вторая заявка рядом с первой не нужна (круг 3, А12)
        doc = same or await create_document_once(
            ctx, "manage_card", DocumentDraftInput(type="card_action", details=details)
        )
    except BankError as err:
        return bank_error_result(err)
    if same is not None:
        ctx.session.last_document_id = same.id
        result.summary_lines.append(wt("card_same", doc_number=same.number))
    if args.action == "block":
        brief = texts.t("operations.manage_card.brief", last4=last4(card.masked_number))
    else:
        brief = wt("briefs.card_action", action=wt(f"card_actions.{args.action}", last4=last4(card.masked_number),
                                                   limit=limit_text))  # fmt: skip
    return document_result(ctx, result, doc, brief)


async def _waiting(ctx: OpContext, details: dict) -> Document | None:
    """Такая же заявка по карте, которую человек ещё не подписал."""
    keys = ("action", "card_id", "new_limit")
    for status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE):
        try:
            rows = await ctx.gw.list_documents_by_type("card_action", status=status, limit=50)
        except (BankError, AttributeError):
            return None
        for doc in rows:
            if all((doc.details or {}).get(k) == details.get(k) for k in keys):
                return doc
    return None


OPERATION = Operation(
    name="manage_card",
    catalog_no=24,
    risk=RiskClass.DRAFT,
    input_model=ManageCardInput,
    handler=manage_card,
    description_for_model=(
        "Бизнес-карта: сведения (action=info), блокировка (block), разблокировка (unblock), новый дневной лимит "
        "(set_limit). Блокировку человек подтверждает одной кнопкой, остальное — кодом. «Заблокируй карту, потерял»."
    ),
    section="products",
    wave=2,
    example="Заблокируй карту, потерял",
    intent=(
        r"(заблокируй|разблокируй|заблокировать|разблокировать|заблакуй|разблакуй)\s+.{0,20}карт|(подними|"
        r"увеличь|снизь|уменьши|измени|поменяй|установи|поставь)\w*\s+.{0,20}лимит|карт\w*\s+.{0,10}(забло"
        r"кируй|разблокируй|блокируй)|потерял\w*\s+карт|украли\s+карт|карт\w*\s+(украли|потерял)"
    ),
)
