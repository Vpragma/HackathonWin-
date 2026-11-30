"""Операция 29: тарифы, комиссии и лимиты (READ). Комиссию по сумме считает банк в предпроверке (Р-13);
без суммы — показываем тариф как есть."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2 import whatif
from apps.agent.tools.wave2.common import money, pick_account, set_view, wlabel, wt
from apps.common.bank import Tariff
from apps.common.money import Currency, format_money
from apps.common.operations import RiskClass

KEYWORDS = (
    ("PAY_URGENT", ("срочн",)),
    ("PAY_BUDGET", ("бюджет", "налог", "фсзн", "имнс")),
    ("PAY_SAME_BANK", ("внутри", "этом же банке", "нашем банке", "свой банк")),
    ("PERSONAL_INCOME", ("личн", "себе на карт")),
    ("CERTIFICATE", ("справк",)),
    ("ACQUIRING", ("эквайринг", "терминал")),
    ("PACKAGE_MONTHLY", ("пакет", "обслуживан", "абонент")),
    ("PAY_OTHER_BANK", ("другой банк", "другом банке", "в другой", "межбанк")),
)


class TariffsInput(OpInput):
    topic: str | None = Field(default=None, description="О чём спросили словами: «платёж в другой банк», «справка»")
    include_limits: bool = Field(default=True, description="Показать лимиты на платежи")
    about: Literal["deposit", "credit", "payment"] | None = Field(
        default=None,
        description="Расчёт «а если», без документа: deposit — сколько принесёт вклад, credit — сколько платить "
        "в месяц, payment — сколько спишется за платёж вместе с комиссией",
    )
    amount: str | None = Field(default=None, description="Сумма расчёта, как назвал человек")
    term: str | None = Field(default=None, description="Срок расчёта словами: «на 3 месяца», «на год»")
    counterparty_id: str | None = Field(default=None, description="Получатель cp_… для расчёта payment")


def describe(t: Tariff) -> str:
    parts = []
    if t.fixed and t.fixed > 0:
        parts.append(format_money(t.fixed, t.currency))
    if t.percent and t.percent > 0:
        parts.append(f"{format(t.percent.normalize(), 'f').replace('.', ',')} %")
    if not parts:
        parts.append(format_money(t.fixed, t.currency))
    text = " + ".join(parts)
    if t.percent and t.percent > 0 and t.min_fee is not None and t.max_fee is not None:
        # комиссия процентом — со своими границами: без них «0,2 %» не скажет, сколько спишется
        text += texts.t("step_results.fee_range", low=format_money(t.min_fee, t.currency),
                        high=format_money(t.max_fee, t.currency))  # fmt: skip
    return text


def pick(tariffs: list[Tariff], topic: str | None) -> list[Tariff]:
    low = (topic or "").lower().replace("ё", "е")
    if not low:
        return tariffs
    for code, words in KEYWORDS:
        if any(w in low for w in words):
            found = [t for t in tariffs if t.code == code]
            if found:
                return found
    return tariffs


async def get_tariffs_and_limits(ctx: OpContext, args: TariffsInput) -> OpResult:
    if args.about is not None:
        return await whatif.answer(ctx, args.about, args.amount, args.term, args.counterparty_id)
    result = OpResult(summary_key="answer")
    tariffs, ev = await ctx.gw.tracked("get_tariffs")
    chosen = pick(tariffs, args.topic)
    step = ctx.step_id
    for t in chosen:
        f = ctx.facts.text(wlabel("tariff_fee", tariff=t.title), describe(t), step=step, event=ev,
                           raw=f"{t.fixed:.2f}")  # fmt: skip
        result.fact_ids.append(f.id)
        result.summary_lines.append(wt("steps.tariff_line", tariff=t.title, fee=describe(t)))
    if args.include_limits:
        acc = await pick_account(ctx, None, Currency.BYN, "get_tariffs_and_limits")
        if not isinstance(acc, OpResult):
            lim, ev_l = await ctx.gw.tracked("get_limits", acc.id)
            rows = (
                ("single", lim.single_payment_max, None),
                ("daily", lim.daily_max, lim.daily_used),
                ("monthly", lim.monthly_max, lim.monthly_used),
            )
            for kind, limit, used in rows:
                if limit is None:
                    continue
                name = texts.t_or(f"limit_names.{kind}", kind)
                f = ctx.facts.money(wlabel("limit_value", limit_name=name), limit, step=step, event=ev_l)
                result.fact_ids.append(f.id)
                result.summary_lines.append(wt("steps.limit_line", limit_name=name, limit=money(limit),
                                               used=money(used) if used is not None else "—"))  # fmt: skip
    first = chosen[0] if chosen else None
    set_view(ctx, result, result.fact_ids[0] if result.fact_ids else None, list(result.fact_ids))
    result.brief = texts.t("operations.get_tariffs_and_limits.brief", tariff=first.title if first else "",
                           fee=describe(first) if first else "")  # fmt: skip
    result.summary_lines.insert(0, result.brief)
    result.data_for_model = {"tariffs": [{"code": t.code, "title": t.title, "fixed": f"{t.fixed:.2f}",
                                          "percent": format(t.percent, "f")} for t in chosen]}  # fmt: skip
    return result


OPERATION = Operation(
    name="get_tariffs_and_limits",
    catalog_no=29,
    risk=RiskClass.READ,
    input_model=TariffsInput,
    handler=get_tariffs_and_limits,
    description_for_model=(
        "Тарифы банка, комиссии и лимиты на платежи. Вызывай на «сколько стоит платёж в другой банк», "
        "«какой у меня лимит». В topic передай, о чём спросили. Расчёт «а если» без документа (about): «сколько "
        "дадут на депозит, если положу 1000», «сколько платить в месяц, если взять 5000», «сколько спишется, если "
        "заплатить 500»."
    ),
    section="service",
    wave=2,
    example="Сколько стоит платёж в другой банк?",
)
