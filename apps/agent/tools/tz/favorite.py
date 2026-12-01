"""Избранное банка из ТЗ: документ с признаком «избранное» служит шаблоном платежа (DRAFT).

Признак меняет данные в банке, поэтому без явного «да» человека он не ставится и не снимается: операция сначала
спрашивает. «Да» — это нажатие кнопки: его записывает код разговора (`resolved`), аргументом операции оно не передаётся,
поэтому ни модель, ни чужая программа подтвердить за человека не могут. Денег признак не двигает, кода не требует.
"""

# ruff: noqa: E501  — длинные строки: шаблоны ответов с подстановками

from __future__ import annotations

from pydantic import Field

from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.tz.common import HISTORY_FROM, T, choose, payments_to, resolve_payee
from apps.common.agent_response import Option
from apps.common.money import format_date, format_money
from apps.common.operations import RiskClass

NAME = "tz_favorite"
AGREED = "favorite_agreed"  # ключ ответа человека в разговоре: «документ:1» — добавить, «документ:0» — убрать


class FavoriteInput(OpInput):
    document_id: str | None = Field(default=None, max_length=32, description="Номер документа")
    counterparty_id: str | None = Field(default=None, max_length=64, description="Контрагент: берётся его последний платёж")
    query: str | None = Field(default=None, max_length=80, description="Как человек назвал контрагента")
    on: bool = Field(default=True, description="Добавить в избранное; False — убрать")


async def tz_favorite(ctx: OpContext, args: FavoriteInput) -> OpResult:
    mine = args.model_dump(exclude_none=True)
    document_id = args.document_id
    if not document_id:
        cp = await resolve_payee(ctx, NAME, args.counterparty_id, args.query, mine)
        if isinstance(cp, OpResult):
            return cp
        rows = await payments_to(ctx, cp, HISTORY_FROM, ctx.today)
        if not rows:
            line = T("payments.none", counterparty=cp.name)
            return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
        document_id = rows[0][0].document_id
    doc, ev = await ctx.gw.tracked("get_document", str(document_id))
    payee = doc.payee.name if doc.payee is not None else ""
    amount = format_money(doc.amount or 0, doc.currency)
    values = {"number": doc.number, "counterparty": payee, "amount": amount, "date": format_date(doc.created_at.date())}
    ctx.facts.text(T("label.document"), doc.number, step=ctx.step_id, event=ev)
    already = bool(doc.details.get("favorite"))
    if already == args.on:
        line = T("fav.already_on" if args.on else "fav.already_off", **values)
        return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)
    agreed = ctx.session.resolved.get(AGREED) == f"{doc.id}:{int(args.on)}"  # ставит только нажатая кнопка «Да»
    if not agreed:
        key = "fav_on" if args.on else "fav_off"
        options = [
            Option(id="o1", label=T(f"ask.{key}.yes"), payload={AGREED: f"{doc.id}:{int(args.on)}"}),
            Option(id="cancel", label=T(f"ask.{key}.no"), payload={"action": "cancel"}),
        ]
        return choose(NAME, key, options, **values)
    await ctx.gw.set_favorite(doc.id, args.on)
    line = T("fav.done_on" if args.on else "fav.done_off", **values)
    return OpResult(summary_lines=[line], summary_key="answer", keep_template=True, brief=line)


OPERATION = Operation(
    name=NAME,
    catalog_no=57,
    risk=RiskClass.DRAFT,
    input_model=FavoriteInput,
    handler=tz_favorite,
    description_for_model="Добавить платёж в избранное (шаблон) или убрать из него. Сначала спрашивает подтверждение.",
    section="payments",
    example="Добавь последний платёж Альфе в избранное",
    intent=r"избранн",
)
