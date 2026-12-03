"""«Открыть раздел»: управление банком через помощника (запись человека 02.12 07:40, Б; work/tz/ASSISTANT-MAP.md).

Помощник не меняет ни денег, ни настроек: он отвечает одной фразой и несёт действие интерфейса — адрес экрана с
параметрами в `view.link_url`. Оболочка рисует по нему «окно в приложение», нажатие открывает сам раздел. Скрыть счёт,
сделать его любимым, подписать, удалить — человек на родном экране своей кнопкой. Класс операции — READ.
"""

# ruff: noqa: E501  — длинные строки: шаблоны ответов

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import Field

from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.periods import resolve_period
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.tz.common import T, Z, all_payments, doc_no, incoming, no_account_line, purses, tail
from apps.common.agent_response import ResponseView
from apps.common.money import format_date, format_money, q
from apps.common.operations import RiskClass

MAX_ROWS = 8

NAME = "tz_open"
ISO = "ISO 20022"
Screen = Literal["requisites", "statement", "accounts", "profile", "actions", "bank", "bankday", "privacy", "rejected", "drafts", "iso", "delete", "stats"]


class OpenInput(OpInput):
    screen: Screen = Field(description="Какой раздел приложения открыть")
    account: str | None = Field(default=None, max_length=8, description="Последние цифры счёта, если названы")
    period: str | None = Field(default=None, max_length=60, description="Период словами для выписки: «за ноябрь»")
    document_id: str | None = Field(default=None, max_length=20, description="Номер документа, если назван")
    date_from: date | None = Field(default=None, description="Начало периода выписки точной датой")
    date_to: date | None = Field(default=None, description="Конец периода выписки точной датой")
    direction: Literal["in", "out"] | None = Field(default=None, description="Выписка: in — только поступления, out — только списания")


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
        said = (args.account or "").strip()[-4:]
        if said.startswith("#") and said[1:].isdigit():
            # «по второму счёту» — по порядку в списке банка; такого по счёту нет — говорим, какие есть (К2)
            nth = int(said[1:])
            if not 1 <= nth <= len(own):
                names = ", ".join(p.name for p in own if p.listed) or "—"
                line = T("answer.no_account_nth", count=str(len(own)), names=names)
                result.summary_lines, result.brief, result.keep_lines = [line], line, 1
                return result
            said = own[nth - 1].acc.iban[-4:]
        pick = next((p for p in own if said and p.acc.iban.endswith(said)), None)
        if said and pick is None:
            # о каком счёте спросили — того и нет: молча показывать другой нельзя (К2)
            line = no_account_line(own, [said])
            result.summary_lines, result.brief, result.keep_lines = [line], line, 1
            return result
        pick = pick or own[0]
        name = tail(pick.acc.iban)
        f_acc = ctx.facts.text(T("open.label_account"), name, step=step, event=None, source="bank")
        result.fact_ids.append(f_acc.id)
        if args.screen == "requisites":
            link, line = f"/tz/requisites/{pick.acc.iban}", T("open.requisites", acc=name)
            extra = await _requisites(ctx, result, pick)
        else:
            if args.date_from or args.date_to:
                start, end = args.date_from or args.date_to, args.date_to or args.date_from
            else:
                period = resolve_period(args.period or "в этом месяце", ctx.today)
                start, end = period.date_from, period.date_to
            f_from = ctx.facts.date(T("open.label_from"), start, step=step, event=None, source="calc")  # type: ignore[arg-type]
            f_to = ctx.facts.date(T("open.label_to"), end, step=step, event=None, source="calc")  # type: ignore[arg-type]
            result.fact_ids += [f_from.id, f_to.id]
            link = f"/tz/statement/{pick.acc.iban}?from={start.isoformat()}&to={end.isoformat()}"  # type: ignore[union-attr]
            if args.direction:
                link += f"&direction={args.direction}"
            line = T("open.statement", acc=name, date_from=format_date(start), date_to=format_date(end))  # type: ignore[arg-type]
            # выписка — строками и итогами в тексте (запись 11:45, п. 5); кнопка «Перейти к выписке» — дополнительно
            extra = await _statement(ctx, result, pick, start, end, args.direction)  # type: ignore[arg-type]
            if not said and len(own) > 1:
                # счёт не назван, а их несколько — выписка по каждому, а не молча по первому
                for other in own:
                    if other is pick:
                        continue
                    other_name = tail(other.acc.iban)
                    result.fact_ids.append(ctx.facts.text(T("open.label_account"), other_name, step=step, event=None, source="bank").id)
                    extra.append(T("open.statement", acc=other_name, date_from=format_date(start), date_to=format_date(end)))  # type: ignore[arg-type]
                    extra += await _statement(ctx, result, other, start, end, args.direction)  # type: ignore[arg-type]
                if args.direction:
                    only = T(f"answer.statement_only_{args.direction}")
                    extra = [x for x in extra if x != only] + [only]
        result.summary_lines = [line, *extra]
        result.brief, result.keep_lines = line, 1 + len(extra)
        result.view = ResponseView(link_url=link)
        return result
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


async def _requisites(ctx: OpContext, result: OpResult, pick: Any) -> list[str]:
    """Реквизиты текстом (запись 11:45, п. 5): IBAN, получатель и УНП — их отправляют контрагенту."""
    try:
        profile, _ev = await ctx.gw.tracked("get_profile")
    except Exception:  # noqa: BLE001 — без профиля реквизиты остаются в окне
        return []
    iban = " ".join(pick.acc.iban[i : i + 4] for i in range(0, len(pick.acc.iban), 4))
    result.fact_ids.append(ctx.facts.text("IBAN", pick.acc.iban, step=ctx.step_id, event=None, source="bank").id)
    name = getattr(profile, "name", "") or getattr(profile, "short_name", "")
    return [T("answer.requisites_line", acc=tail(pick.acc.iban), iban=iban, name=name)]


async def _statement(ctx: OpContext, result: OpResult, pick: Any, start: date, end: date, direction: str | None) -> list[str]:
    """Выписка текстом: поступления и (или) списания счёта за период строками. «Только поступления» — ни одного списания (С7)."""
    step = ctx.step_id
    lines: list[str] = []
    acc = tail(pick.acc.iban)
    span = {"acc": acc, "date_from": format_date(start), "date_to": format_date(end)}
    for side in ("in", "out"):
        if direction and side != direction:
            continue
        rows = await (incoming(ctx, start, end) if side == "in" else all_payments(ctx, start, end))
        rows = [r for r in rows if r[1].id == pick.acc.id]
        if not rows:
            lines.append(T(f"answer.statement_{side}_none", **span))
            continue
        ids = [ctx.facts.money(T("label.payment", number=doc_no(t), date=format_date(t.booked_at.date())), t.amount, t.currency,
                               step=step, event=ev).id for t, _a, ev in rows]  # fmt: skip
        total = q(sum((t.amount for t, _a, _e in rows), Z))
        f_total = ctx.facts.money(T("answer.label_income") if side == "in" else T("label.planned"), total, step=step, event=None,
                                  source="calc", derived_from=ids, formula=" + ".join(ids))  # fmt: skip
        f_count = ctx.facts.count(T("label.payments_count"), len(rows), step=step, event=None, source="calc")
        result.fact_ids += [*ids, f_total.id, f_count.id]
        lines.append(T(f"answer.statement_{side}", count=f_count.value, amount=format_money(total), **span))
        for t, _a, _e in rows[:MAX_ROWS]:
            result.fact_ids.append(ctx.facts.text(T("label.document"), doc_no(t), step=step, event=None).id)
            lines.append(T(f"answer.statement_row_{side}", number=doc_no(t), date=format_date(t.booked_at.date()),
                           amount=format_money(t.amount, t.currency), counterparty=t.counterparty_name, purpose=t.purpose or "—"))  # fmt: skip
        if len(rows) > MAX_ROWS:
            lines.append(T("answer.income_more" if side == "in" else "payments.more", count=str(len(rows) - MAX_ROWS)))
    if direction:
        lines.append(T(f"answer.statement_only_{direction}"))
    return lines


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
