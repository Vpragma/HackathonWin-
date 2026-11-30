"""Операция 5: выписка файлом для бухгалтера (READ). Остатки и обороты даёт банк (`Statement`), файл xlsx собирает
код через openpyxl и кладёт в каталог данных помощника; в ответе — имя файла и факты об остатках и оборотах."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

from openpyxl import Workbook
from openpyxl.styles import Font
from pydantic import Field

from apps.agent import texts
from apps.agent.tools.context import OpContext, OpResult
from apps.agent.tools.registry import Operation, OpInput
from apps.agent.tools.wave2.common import (
    category_name,
    money,
    period_assumption,
    period_of,
    pick_account,
    set_view,
    wlabel,
    wlist,
    wt,
)
from apps.common.agent_response import ViewFile
from apps.common.bank_wave2 import Statement
from apps.common.money import Currency, format_date
from apps.common.operations import RiskClass
from apps.common.settings import WEB_PREFIX_BANK

MONEY_FORMAT = "#,##0.00"


class ExportStatementInput(OpInput):
    period: str | None = Field(default=None, description="Период словами: «за ноябрь», «за прошлый месяц»")
    date_from: date | None = Field(default=None, description="Начало периода, если названо точно")
    date_to: date | None = Field(default=None, description="Конец периода")
    account_id: str | None = Field(default=None, description="Счёт acc_…; не указан — расчётный в BYN")
    file_format: Literal["xlsx"] = Field(default="xlsx", description="Формат файла: пока только Excel")


def export_dir(ctx: OpContext) -> Path:
    path = ctx.settings.service_data_dir("agent") / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_xlsx(path: Path, st: Statement, iban: str, client: str, unp: str, today: date) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = wt("statement_file.sheet")
    ws.append([wt("statement_file.title", iban=iban)])
    ws["A1"].font = Font(bold=True, size=12)
    ws.append([wt("statement_file.client", client=client, unp=unp)])
    ws.append([wt("statement_file.period", date_from=format_date(st.date_from), date_to=format_date(st.date_to))])
    ws.append([])
    for key, value in (("opening", st.opening_balance), ("debit", st.turnover_debit), ("credit", st.turnover_credit),
                       ("closing", st.closing_balance)):  # fmt: skip
        ws.append([wt(f"statement_file.{key}"), value, st.currency.value])
        ws.cell(row=ws.max_row, column=2).number_format = MONEY_FORMAT
    ws.append([])
    ws.append(wlist("statement_file.columns"))
    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True)
    for tr in st.transactions:
        debit = tr.amount if tr.direction == "debit" else None
        credit = tr.amount if tr.direction == "credit" else None
        ws.append([format_date(tr.booked_at), debit, credit, tr.counterparty_name, tr.purpose,
                   category_name(tr.category or "other")])  # fmt: skip
        ws.cell(row=ws.max_row, column=2).number_format = MONEY_FORMAT
        ws.cell(row=ws.max_row, column=3).number_format = MONEY_FORMAT
    ws.append([])
    ws.append([wt("statement_file.generated", date=format_date(today))])
    for col, width in zip("ABCDEF", (12, 14, 14, 36, 60, 22), strict=True):
        ws.column_dimensions[col].width = width
    wb.save(path)


async def export_statement(ctx: OpContext, args: ExportStatementInput) -> OpResult:
    result = OpResult(summary_key="answer")
    period = period_of(ctx, args.period or wt("phrases.last_month"), args.date_from, args.date_to)
    period_assumption(result, period)
    acc = await pick_account(ctx, args.account_id, Currency.BYN, "export_statement")
    if isinstance(acc, OpResult):
        return acc
    st, ev = await ctx.gw.tracked("get_statement", acc.id, period.date_from, period.date_to)
    profile = await ctx.gw.get_profile()
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", f"{acc.id}_{period.date_from:%Y%m%d}_{period.date_to:%Y%m%d}")
    name = f"statement_{safe}_{ctx.trace_id[-8:]}.xlsx"
    write_xlsx(export_dir(ctx) / name, st, acc.iban, profile.name, profile.unp, ctx.today)
    step = ctx.step_id
    facts = [
        ctx.facts.money(wlabel("opening_balance"), st.opening_balance, st.currency, step=step, event=ev),
        ctx.facts.money(wlabel("turnover_debit"), st.turnover_debit, st.currency, step=step, event=ev),
        ctx.facts.money(wlabel("turnover_credit"), st.turnover_credit, st.currency, step=step, event=ev),
        ctx.facts.money(wlabel("closing_balance"), st.closing_balance, st.currency, step=step, event=ev),
        ctx.facts.count(wlabel("operations_count"), len(st.transactions), step=step, event=ev),
        ctx.facts.text(wlabel("file_name"), name, step=step, event=None, source="calc"),
    ]
    result.fact_ids += [f.id for f in facts]
    set_view(ctx, result, facts[3].id, [facts[0].id, facts[1].id, facts[2].id, facts[3].id], facts[3].id,
             (period.date_from, period.date_to), file_name=name)  # fmt: skip
    # файл человек скачивает кнопкой под ответом — у банка, по своему пропуску (круг 2, п. 31: «скачать негде»)
    assert result.view is not None
    dates = {"date_from": period.date_from.isoformat(), "date_to": period.date_to.isoformat()}
    base = f"{WEB_PREFIX_BANK}/v1/accounts/{acc.id}/statement-file"
    result.view.files = [
        ViewFile(file_label=wt(f"statement_file.download_{kind}"),
                 file_url=f"{base}?{urlencode({'format': kind, **dates})}",
                 file_name=f"statement_{period.date_from:%Y%m%d}_{period.date_to:%Y%m%d}.{kind}")
        for kind in ("xlsx", "pdf")
    ]  # fmt: skip
    result.keep_template = True  # слова «файл готов, скачайте кнопкой» не теряются в пересказе модели
    result.summary_lines.append(wt("steps.statement_ready", opening=money(st.opening_balance, st.currency),
                                   debit=money(st.turnover_debit, st.currency),
                                   credit=money(st.turnover_credit, st.currency),
                                   closing=money(st.closing_balance, st.currency)))  # fmt: skip
    result.brief = texts.t("operations.export_statement.brief", date_from=format_date(period.date_from),
                           date_to=format_date(period.date_to), file_format=wt(f"file_formats.{args.file_format}"),
                           count=len(st.transactions))  # fmt: skip
    result.summary_lines.insert(0, wt("statement_file.ready", date_from=format_date(period.date_from),
                                      date_to=format_date(period.date_to), count=len(st.transactions)))  # fmt: skip
    result.data_for_model = {
        "file": name, "file_format": args.file_format, "count": len(st.transactions),
        "opening": f"{st.opening_balance:.2f}", "closing": f"{st.closing_balance:.2f}",
    }  # fmt: skip
    return result


OPERATION = Operation(
    name="export_statement",
    catalog_no=5,
    risk=RiskClass.READ,
    input_model=ExportStatementInput,
    handler=export_statement,
    description_for_model=(
        "Сделать выписку по счёту за период файлом Excel для бухгалтера. Остатки и обороты берутся из банка. "
        "Вызывай на «сделай выписку за ноябрь в Excel», «скинь выписку бухгалтеру»."
    ),
    section="accounts",
    wave=2,
    example="Сделай выписку за ноябрь в Excel",
)
