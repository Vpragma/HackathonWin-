"""Операция 35: проверка получателя по реестрам (READ). «Светофор»: цвет, причина, источник и дата.

Сама проверка и её тексты — в `apps/agent/tools/payee.py`: тем же кодом пользуется платёж перед подписью.
"""

from __future__ import annotations

from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.payee import registry_check, registry_check_item, short_source
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import clarify, resolve_counterparty, wlabel
from apps.common.agent_response import Option
from apps.common.bank import DocStatus
from apps.common.money import format_date
from apps.common.operations import RiskClass


class CheckPayeeInput(OpInput):
    counterparty_id: str | None = Field(
        default=None,
        description="Кого проверить: идентификатор, метка или название. Пусто — получатель, о котором шла речь",
    )


async def check_payee(ctx: OpContext, args: CheckPayeeInput) -> OpResult:
    last = None if ctx.session.nobody else ctx.session.last_counterparty_id
    wanted = args.counterparty_id or last or ctx.session.resolved.get("counterparty_id")
    if not wanted:
        # «Проверь этого поставщика» без имени: чаще всего речь о получателе документа, который ждёт подписи
        docs, _ = await ctx.gw.tracked("list_documents", limit=50)
        options: list[Option] = []
        seen: set[str] = set()
        for doc in docs:
            payee = doc.payee
            if doc.status not in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE) or payee is None:
                continue
            if payee.id in seen or payee.kind == "budget" or len(options) >= 4:
                continue
            seen.add(payee.id)
            label = texts.t("clarify.counterparty.option", counterparty=payee.name, unp=payee.unp or "")
            options.append(Option(id=f"o{len(options) + 1}", label=label, payload={"counterparty_id": payee.id}))
        return clarify("counterparty", "payee_check", options, "check_payee")
    cp = await resolve_counterparty(ctx, wanted, "check_payee")
    if isinstance(cp, OpResult):
        return cp
    result = OpResult(summary_key="answer", keep_template=True)
    step = ctx.step_id
    found = await registry_check(ctx, cp)
    item = registry_check_item(found)
    result.checks.append(item)
    f_name = ctx.facts.text(wlabel("payee_checked"), cp.name, step=step, event=None)
    result.fact_ids.append(f_name.id)
    if found is None:
        level_text = texts.t("registry.levels.not_checked")
        lines = [f"{cp.name}: {level_text.lower()}.", texts.t("registry.level_hints.not_checked")]
    else:
        level_text = texts.t(f"registry.levels.{found.level}")
        f_level = ctx.facts.text(wlabel("payee_level"), level_text, step=step, event=None, source="registry")
        f_date = ctx.facts.date(wlabel("payee_checked_at"), found.checked_at.date(), step=step, event=None,
                                source="registry")  # fmt: skip
        result.fact_ids += [f_level.id, f_date.id]
        if found.level in ("yellow", "red") and found.reasons:
            # уровень и «решаете вы» — одной строкой: ниже причина с источником и датой, и всё в пределе трёх строк
            # (иначе строка с датой уходила в список под ответом — tests/test_payee_light.py)
            hint = texts.t(f"registry.level_hints_short.{found.level}")
            lines = [f"{cp.name}: {level_text.lower()}. {hint}"]
        else:
            lines = [f"{cp.name}: {level_text.lower()}.", texts.t(f"registry.level_hints.{found.level}")]
        for reason in found.reasons:
            # короткое имя реестра: полное бывает длиной в абзац, и строка с причиной и датой уходила из ответа
            # в список под ним (tests/test_payee_light.py)
            lines.append(texts.t("registry.reason_line", registry=short_source(reason.registry),
                                 finding=reason.finding, as_of=reason.as_of))  # fmt: skip
    result.summary_lines = lines
    result.brief = texts.t("operations.check_payee.brief", counterparty=cp.name, date=format_date(ctx.today),
                           result=level_text.lower())  # fmt: skip
    result.data_for_model = {
        "counterparty_id": cp.id,
        "level": found.level if found else "not_checked",
        "records": [r.model_dump() for r in found.reasons] if found else [],
    }
    return result


OPERATION = Operation(
    name="check_payee",
    catalog_no=35,
    risk=RiskClass.READ,
    input_model=CheckPayeeInput,
    handler=check_payee,
    description_for_model=(
        "Проверка получателя по реестрам: статус в ЕГР, реестр повышенного риска, банкротство, исполнительные "
        "производства. Отвечает цветом, причиной, источником и датой. Платёж не блокирует. Вызывай на «проверь "
        "этого поставщика», «этот получатель вообще живой?»."
    ),
    section="protection",
    wave=3,
    example="Проверь этого поставщика",
)
