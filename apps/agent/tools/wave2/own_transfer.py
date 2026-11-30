"""Операция 16: перевод между своими счетами и личный доход (DRAFT, подтверждение кодом). Куда переводить,
не угадываем: не понятно — вопрос с вариантами (другие свои счета в той же валюте или личная карта)."""

from __future__ import annotations

import re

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
    funds_or_error,
    money,
    not_found,
    pick_account,
    remaining_line,
    wt,
)
from apps.common.agent_response import Assumption, Option
from apps.common.bank import BankError, DocumentDraftInput
from apps.common.money import Currency, q
from apps.common.operations import RiskClass


class OwnTransferInput(OpInput):
    amount: str | None = Field(default=None, description="Сумма, как назвал человек")
    to_account_id: str | None = Field(default=None, description="Свой счёт зачисления acc_…")
    personal_income: bool | None = Field(default=None, description="true — себе на личную карту (личный доход)")
    from_account_id: str | None = Field(default=None, description="Счёт списания acc_…; не указан — расчётный BYN")
    purpose: str | None = Field(default=None, max_length=210, description="Назначение, если человек назвал")


# «переведи себе 2,5 тыс», «скинь мне на жизнь»: «себе» — это личная карта (личный доход), а не депозит фирмы.
# Свой счёт назван («на депозит», «на валютный счёт») — это перевод между счетами (корпус, H-624).
SELF_RE = re.compile(r"(?<![а-яё])(себе|сабе|мне|на\s+жизнь)(?![а-яё])")
ACCOUNT_WORD_RE = re.compile(r"(?<![а-яё])(депозит\w*|сч[её]т\w*|накопит\w*|резерв\w*|валютн\w*)")


async def create_own_transfer(ctx: OpContext, args: OwnTransferInput) -> OpResult:
    result = OpResult()
    amount = amount_of(ctx, args.amount, operation="create_own_transfer")
    if isinstance(amount, OpResult):
        return amount
    if amount is None:
        return ask_amount("create_own_transfer", "question_own")
    src = await pick_account(ctx, args.from_account_id, Currency.BYN, "create_own_transfer", result)
    if isinstance(src, OpResult):
        return src
    accounts, _ = await ctx.gw.tracked("list_accounts")
    to_id = ctx.session.resolved.get("to_account_id") or args.to_account_id
    personal = ctx.session.resolved.get("personal_income", args.personal_income)
    said = (ctx.session.message or "").lower().replace("ё", "е")
    if not to_id and not personal and SELF_RE.search(said) and not ACCOUNT_WORD_RE.search(said):
        personal = True
        result.assumptions.append(
            Assumption(kind="other", text=texts.t("assumptions.personal_income", words=SELF_RE.search(said).group(1)))
        )
    if not to_id and not personal:
        options = [Option(id=f"o{i}", label=wt("clarify.transfer_target.option_account", account=a.title),
                          payload={"to_account_id": a.id})
                   for i, a in enumerate((a for a in accounts if a.id != src.id and a.currency == src.currency
                                          and a.status == "active"), start=1)]  # fmt: skip
        options.append(Option(id="personal", label=wt("clarify.transfer_target.option_personal"),
                              payload={"personal_income": True}))  # fmt: skip
        return clarify("account", "transfer_target", options, "create_own_transfer")
    if personal:
        details = {"kind": "personal_income"}
        to_title = wt("clarify.transfer_target.option_personal")
        to_account_id = None
    else:
        dst = next((a for a in accounts if a.id == to_id), None)
        if dst is None:
            return not_found("account")
        details, to_title, to_account_id = {"kind": "between_accounts"}, dst.title, dst.id
    after = await funds_or_error(ctx, src, amount, result)
    if isinstance(after, OpResult):
        return after
    draft = DocumentDraftInput(type="own_transfer", from_account_id=src.id, to_account_id=to_account_id,
                               amount=amount, currency=Currency(src.currency.value),
                               purpose=(args.purpose or "")[:210], details=details)  # fmt: skip
    try:
        doc = await create_document_once(ctx, "create_own_transfer", draft)
    except BankError as err:
        return bank_error_result(err, account=src.title, amount=money(amount))
    remaining_line(ctx, result, q(after - doc.fee), src.currency, doc)
    brief = texts.t("operations.create_own_transfer.brief", amount=money(amount), account=src.title,
                    to_account=to_title)  # fmt: skip
    return document_result(ctx, result, doc, brief)


OPERATION = Operation(
    name="create_own_transfer",
    catalog_no=16,
    risk=RiskClass.DRAFT,
    input_model=OwnTransferInput,
    handler=create_own_transfer,
    description_for_model=(
        "Перевод между своими счетами (to_account_id) или себе на личную карту как личный доход "
        "(personal_income=true). Подтверждает человек кодом. Вызывай на «переведи себе на карту 2 000»."
    ),
    section="payments",
    wave=2,
    example="Переведи себе на карту 2 000",
    intent=(
        r"себе\s+на\s+карт|сабе\s+на\s+карт|мне\s+на\s+карт|на\s+свою\s+карт|личн\w+\s+доход|переведи\s+се"
        r"бе|(скинь|кинь|перекинь|перакинь)\s+(мне|себе|сабе)|между\s+своими|на\s+свой\s+сч[её]т|на\s+жизн"
        r"ь"
    ),
)
