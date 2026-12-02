"""«Открыть раздел»: управление банком через помощника (запись человека 02.12 07:40, Б; work/tz/ASSISTANT-MAP.md).

Помощник не меняет ни денег, ни настроек: он отвечает одной фразой и несёт действие интерфейса — адрес экрана с
параметрами в `view.link_url`. Оболочка рисует по нему «окно в приложение», нажатие открывает сам раздел. Скрыть счёт,
сделать его любимым, подписать, удалить — человек на родном экране своей кнопкой. Класс операции — READ.
"""

# ruff: noqa: E501  — длинные строки: шаблоны ответов

from __future__ import annotations

from typing import Literal

from pydantic import Field

from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.periods import resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.tz.common import T, purses, tail
from apps.common.agent_response import ResponseView
from apps.common.money import format_date
from apps.common.operations import RiskClass

NAME = "tz_open"
ISO = "ISO 20022"
Screen = Literal["requisites", "statement", "accounts", "profile", "actions", "bank", "bankday", "privacy", "rejected", "drafts", "iso", "delete", "stats"]


class OpenInput(OpInput):
    screen: Screen = Field(description="Какой раздел приложения открыть")
    account: str | None = Field(default=None, max_length=8, description="Последние цифры счёта, если названы")
    period: str | None = Field(default=None, max_length=60, description="Период словами для выписки: «за ноябрь»")
    document_id: str | None = Field(default=None, max_length=20, description="Номер документа, если назван")


async def tz_open(ctx: OpContext, args: OpenInput) -> OpResult:
    result = OpResult(summary_key="answer", keep_template=True)
    step = ctx.step_id
    link = ""
    line = ""
    if args.screen in ("requisites", "statement"):
        own = [p for p in await purses(ctx) if p.listed] or await purses(ctx)
        if not own:
            result.summary_lines = [T("money.no_accounts")]
            return result
        pick = next((p for p in own if args.account and p.acc.iban.endswith(args.account)), own[0])
        name = tail(pick.acc.iban)
        f_acc = ctx.facts.text(T("open.label_account"), name, step=step, event=None, source="bank")
        result.fact_ids.append(f_acc.id)
        if args.screen == "requisites":
            link, line = f"/tz/requisites/{pick.acc.iban}", T("open.requisites", acc=name)
        else:
            period = resolve_period(args.period or "в этом месяце", ctx.today)
            f_from = ctx.facts.date(T("open.label_from"), period.date_from, step=step, event=None, source="calc")
            f_to = ctx.facts.date(T("open.label_to"), period.date_to, step=step, event=None, source="calc")
            result.fact_ids += [f_from.id, f_to.id]
            link = f"/tz/statement/{pick.acc.iban}?from={period.date_from.isoformat()}&to={period.date_to.isoformat()}"
            line = T("open.statement", acc=name, date_from=format_date(period.date_from), date_to=format_date(period.date_to))
    elif args.screen in ("iso", "delete") and args.document_id:
        f_doc = ctx.facts.text(T("open.label_doc"), args.document_id, step=step, event=None, source="user")
        result.fact_ids.append(f_doc.id)
        link = f"/tz/documents/{args.document_id}"
        line = T(f"open.{args.screen}", number=args.document_id, format=ISO)
    else:
        screen = {"iso": "rejected", "delete": "drafts"}.get(args.screen, args.screen) if args.screen in ("iso", "delete") else args.screen
        link = {
            "accounts": "/tz/accounts", "profile": "/tz/profile", "actions": "/tz/actions", "bank": "/tz/bank",
            "bankday": "/tz/bank-day", "privacy": "/tz/privacy", "rejected": "/tz/documents?tab=rejected",
            "drafts": "/tz/documents?tab=drafts", "stats": "/tz/stats",
        }[screen]  # fmt: skip
        line = T(f"open.{args.screen}_any" if args.screen in ("iso", "delete") else f"open.{args.screen}", format=ISO)
    result.summary_lines = [line]
    result.brief = line
    result.view = ResponseView(link_url=link)
    return result


OPERATION = Operation(
    name=NAME,
    catalog_no=59,
    risk=RiskClass.READ,
    input_model=OpenInput,
    handler=tz_open,
    description_for_model="Открыть раздел приложения: реквизиты, выписку, настройку счетов, профиль, журнал действий, "
    "реквизиты банка, банковский день, защиту данных, отклонённые документы. Ничего не меняет — показывает экран.",
    section="accounts",
    example="Скинь реквизиты счёта",
)
